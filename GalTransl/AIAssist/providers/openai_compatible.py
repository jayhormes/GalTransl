from __future__ import annotations

import json
import logging
import re
from typing import Any

from GalTransl.AIAssist.config import (
    AIAssistConfigurationError,
    AIAssistProviderError,
)
from GalTransl.AIAssist.providers.base import AIAssistProvider

LOGGER = logging.getLogger("GalTransl")

# 推理模型 think 吃光額度時的自動升級上限
_MAX_TOKENS_CEILING = 65536


class AIAssistTruncatedOutputError(AIAssistProviderError):
    """輸出被 completion 額度截斷（think 未收尾或內容為空）；可加大額度重試。"""


class AIAssistNonJsonOutputError(AIAssistProviderError):
    """模型回了散文／Markdown 而非 JSON；可附糾正指示重試。"""


def _strip_json_fence(text: str) -> str:
    # 推理模型（MiniMax/llama.cpp 等）常在内容前带 <think> 块，先剥除再解析。
    # fence 允许出现在任意位置（M3 会在 fence 后再补散文说明），取第一个 fence 内容。
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    match = re.search(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL)
    return match.group(1) if match else text


def _scan_json_objects(text: str) -> list[dict[str, Any]]:
    """扫描文本中所有可独立解析的 JSON object（raw_decode 从每个 '{' 尝试）。"""
    decoder = json.JSONDecoder()
    found: list[dict[str, Any]] = []
    pos = 0
    while True:
        start = text.find("{", pos)
        if start < 0:
            break
        try:
            value, end = decoder.raw_decode(text, start)
        except Exception:
            pos = start + 1
            continue
        if isinstance(value, dict):
            found.append(value)
        pos = end
    return found


def parse_json_content(content: str) -> dict[str, Any]:
    """从模型内容中解析 JSON object，含多级容错：

    1. 剥 <think>、抽任意位置的 ``` fence 后直接解析
    2. 失败时扫描全部可解析的 {…} 片段，取最大的 object（容忍前后 prose 与多段 JSON）
    3. 未闭合的 <think>（reasoning 吃光 completion 额度）给出明确错误
    """
    text = _strip_json_fence(str(content or ""))
    if not text or text.lstrip().startswith("<think>"):
        raise AIAssistTruncatedOutputError(
            "AI Assist endpoint returned reasoning without a final answer "
            "(likely max_tokens exhausted inside <think>); raise maxTokens or use a larger budget"
        )
    try:
        parsed = json.loads(text)
    except Exception:
        objects = _scan_json_objects(text)
        if not objects:
            raise AIAssistNonJsonOutputError(
                f"AI Assist endpoint returned non-JSON content: {text[:120]!r}"
            )
        parsed = max(objects, key=lambda obj: len(json.dumps(obj, ensure_ascii=False)))
    if not isinstance(parsed, dict):
        raise AIAssistNonJsonOutputError("AI Assist output must be a JSON object")
    return parsed


class OpenAICompatibleProvider(AIAssistProvider):
    """HTTP provider for OpenAI-compatible chat-completions endpoints."""

    def __init__(self, config: dict[str, Any], options: dict[str, Any]) -> None:
        super().__init__(config, options)
        self.endpoint = str(options.get("endpoint", "")).strip().rstrip("/")
        self.api_key = str(options.get("apiKey", "")).strip()
        self.use_response_format = bool(options.get("responseFormat", True))
        self.send_reasoning_effort = bool(options.get("sendReasoningEffort", True))
        # 推理模型的 think 会占用 completion 额度；上限太低时 think 没收尾、拿不到答案
        self.max_tokens = max(256, int(options.get("maxTokens", 16384)))
        self._client = None
        if not self.endpoint:
            raise AIAssistConfigurationError(
                "aiAssist.providerOptions.openai-compatible.endpoint is required"
            )
        if not self.api_key:
            raise AIAssistConfigurationError(
                "aiAssist.providerOptions.openai-compatible.apiKey is required"
            )

    async def start(self) -> None:
        if self._client is not None:
            return
        try:
            from openai import AsyncOpenAI
        except ImportError as exc:
            raise AIAssistProviderError(
                "the openai package is required for the openai-compatible AI Assist provider"
            ) from exc
        self._client = AsyncOpenAI(
            api_key=self.api_key,
            base_url=self.endpoint,
            timeout=self.timeout,
        )

    async def close(self) -> None:
        if self._client is not None:
            await self._client.close()
            self._client = None

    async def status(self) -> dict[str, Any]:
        await self.start()
        try:
            response = await self._client.models.list()
            models = [str(item.id) for item in response.data]
        except Exception as exc:
            raise AIAssistProviderError(f"failed to list models: {exc}") from exc
        return {
            "provider": "openai-compatible",
            "available": self.model in models,
            "model": self.model,
            "reasoningEffort": self.effort,
            "models": models,
        }

    async def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        output_schema: dict[str, Any],
    ) -> dict[str, Any]:
        await self.start()
        max_tokens = self.max_tokens
        corrective_used = False
        # response_format 不保證被端點尊重（MiniMax 等會直接回 Markdown 報告，
        # 或用自創的 key 包 items），system prompt 一律明文要求純 JSON 並附上 schema
        messages: list[dict[str, str]] = [
            {
                "role": "system",
                "content": system_prompt
                + "\n輸出格式：只輸出一個符合以下 JSON Schema 的 JSON object，"
                + "不要 Markdown、標題、說明文字或程式碼圍欄。\nJSON Schema："
                + json.dumps(output_schema, ensure_ascii=False),
            },
            {"role": "user", "content": user_prompt},
        ]
        while True:
            kwargs: dict[str, Any] = {
                "model": self.model,
                "messages": list(messages),
                "max_tokens": max_tokens,
            }
            if self.effort and self.send_reasoning_effort:
                kwargs["reasoning_effort"] = self.effort
            if self.use_response_format:
                kwargs["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {
                        "name": "galtransl_ai_assist",
                        "strict": True,
                        "schema": output_schema,
                    },
                }
            try:
                response = await self._client.chat.completions.create(**kwargs)
            except Exception as exc:
                # 部分相容端點不接受 response_format：自動退回無格式重試一次
                if "response_format" in kwargs:
                    kwargs.pop("response_format", None)
                    try:
                        response = await self._client.chat.completions.create(**kwargs)
                    except Exception as retry_exc:
                        raise AIAssistProviderError(
                            f"AI Assist endpoint request failed: {retry_exc}"
                        ) from retry_exc
                else:
                    raise AIAssistProviderError(
                        f"AI Assist endpoint request failed: {exc}"
                    ) from exc
            content = response.choices[0].message.content
            try:
                if not isinstance(content, str):
                    raise AIAssistTruncatedOutputError(
                        "AI Assist endpoint returned no text"
                    )
                return parse_json_content(content)
            except AIAssistTruncatedOutputError:
                # 推理模型 think 吃光 completion 額度：自動加大上限重試
                escalated = min(max(max_tokens * 4, 32768), _MAX_TOKENS_CEILING)
                if escalated <= max_tokens:
                    raise
                LOGGER.warning(
                    "AI Assist output truncated at max_tokens=%s; retrying with %s",
                    max_tokens,
                    escalated,
                )
                max_tokens = escalated
            except AIAssistNonJsonOutputError:
                # 模型無視格式指示回了散文／Markdown：附上原回覆與 schema 糾正重試一次
                if corrective_used:
                    raise
                corrective_used = True
                LOGGER.warning(
                    "AI Assist returned non-JSON output; retrying with corrective instruction"
                )
                messages = messages + [
                    {"role": "assistant", "content": str(content)[:2000]},
                    {
                        "role": "user",
                        "content": (
                            "上一則回覆不是 JSON。請重新輸出：只允許一個符合以下 JSON Schema 的 "
                            "JSON object，不要任何其他文字、標題或程式碼圍欄。\n"
                            + json.dumps(output_schema, ensure_ascii=False)
                        ),
                    },
                ]
