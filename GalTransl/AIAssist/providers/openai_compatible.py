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
    # 推理模型（本地 llama.cpp 等）常在内容前带 <think> 块，先剥除再解析
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    match = re.fullmatch(r"\s*```(?:json)?\s*(.*?)\s*```\s*", text, flags=re.DOTALL)
    return match.group(1) if match else text


class OpenAICompatibleProvider(AIAssistProvider):
    """HTTP provider for OpenAI-compatible chat-completions endpoints."""

    def __init__(self, config: dict[str, Any], options: dict[str, Any]) -> None:
        super().__init__(config, options)
        self.endpoint = str(options.get("endpoint", "")).strip().rstrip("/")
        self.api_key = str(options.get("apiKey", "")).strip()
        self.use_response_format = bool(options.get("responseFormat", True))
        self.send_reasoning_effort = bool(options.get("sendReasoningEffort", True))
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
            content = response.choices[0].message.content
            if not isinstance(content, str):
                raise AIAssistProviderError("AI Assist endpoint returned no text")
            parsed = json.loads(_strip_json_fence(content))
        except AIAssistProviderError:
            raise
        except Exception as exc:
            raise AIAssistProviderError(f"AI Assist endpoint request failed: {exc}") from exc
        if not isinstance(parsed, dict):
            raise AIAssistProviderError("AI Assist output must be a JSON object")
        return parsed
