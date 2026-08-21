from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Callable

from GalTransl.AIAssist.config import AIAssistConfigurationError


class AIAssistProvider(ABC):
    """Provider boundary used by AI Assist workflows.

    Providers only need to accept instructions plus JSON Schema and return the
    parsed JSON result. Translation/cache knowledge stays in ``AIAssistService``.
    """

    def __init__(self, config: dict[str, Any], options: dict[str, Any]) -> None:
        self.config = config
        self.options = options
        self.model = str(config["model"])
        self.effort = str(config["reasoningEffort"])
        self.timeout = float(config.get("timeoutSeconds", 600))

    async def __aenter__(self) -> "AIAssistProvider":
        await self.start()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.close()

    async def start(self) -> None:
        return None

    async def close(self) -> None:
        return None

    @abstractmethod
    async def status(self) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    async def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        output_schema: dict[str, Any],
    ) -> dict[str, Any]:
        raise NotImplementedError


ProviderFactory = Callable[[dict[str, Any], dict[str, Any]], AIAssistProvider]
_PROVIDERS: dict[str, ProviderFactory] = {}


def register_provider(name: str, factory: ProviderFactory) -> None:
    normalized = str(name).strip().lower()
    if not normalized:
        raise ValueError("provider name cannot be empty")
    _PROVIDERS[normalized] = factory


def create_provider(config: dict[str, Any], options: dict[str, Any]) -> AIAssistProvider:
    # Lazy imports keep optional provider dependencies out of normal translation.
    if not _PROVIDERS:
        from GalTransl.AIAssist.providers.app_server import AppServerProvider
        from GalTransl.AIAssist.providers.openai_compatible import OpenAICompatibleProvider

        register_provider("app-server", AppServerProvider)
        register_provider("openai-compatible", OpenAICompatibleProvider)

    provider_name = str(config.get("provider", "")).strip().lower()
    factory = _PROVIDERS.get(provider_name)
    if factory is None:
        available = ", ".join(sorted(_PROVIDERS))
        raise AIAssistConfigurationError(
            f"unsupported aiAssist provider: {provider_name}; available: {available}"
        )
    return factory(config, options)
