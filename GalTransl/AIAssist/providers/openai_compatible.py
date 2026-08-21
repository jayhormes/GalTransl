from __future__ import annotations

import json
import re
from typing import Any

from GalTransl.AIAssist.config import (
    AIAssistConfigurationError,
    AIAssistProviderError,
)
from GalTransl.AIAssist.providers.base import AIAssistProvider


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
        raise AIAssistProviderError(
            "AI Assist endpoint returned reasoning without a final answer "
            "(likely max_tokens exhausted inside <think>); raise maxTokens or use a larger budget"
        )
    try:
        parsed = json.loads(text)
    except Exception:
        objects = _scan_json_objects(text)
        if not objects:
            raise AIAssistProviderError(
                f"AI Assist endpoint returned non-JSON content: {text[:120]!r}"
            )
        parsed = max(objects, key=lambda obj: len(json.dumps(obj, ensure_ascii=False)))
    if not isinstance(parsed, dict):
        raise AIAssistProviderError("AI Assist output must be a JSON object")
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
        self.max_tokens = max(256, int(options.get("maxTokens", 8192)))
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
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "max_tokens": self.max_tokens,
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
                raise AIAssistProviderError(f"AI Assist endpoint request failed: {exc}") from exc
        content = response.choices[0].message.content
        if not isinstance(content, str):
            raise AIAssistProviderError("AI Assist endpoint returned no text")
        return parse_json_content(content)
