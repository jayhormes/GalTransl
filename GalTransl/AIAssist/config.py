from __future__ import annotations

from copy import deepcopy
from typing import Any


DEFAULT_AI_ASSIST_CONFIG: dict[str, Any] = {
    "enabled": False,
    "provider": "app-server",
    "model": "gpt-5.6-luna",
    "reasoningEffort": "max",
    "timeoutSeconds": 600,
    "providerOptions": {
        "app-server": {
            "command": "codex",
            "args": ["app-server"],
            "transport": "stdio",
            "validateModel": True,
        },
        "openai-compatible": {
            "endpoint": "https://api.openai.com/v1",
            "apiKey": "",
            "responseFormat": True,
            "sendReasoningEffort": True,
        },
    },
    "repair": {
        "batchSize": 12,
        "contextLines": 2,
        "maxItems": 50,
    },
    "preprocess": {
        "batchSize": 12,
        "contextLines": 2,
        "maxItems": 50,
        "autoEnablePlugin": True,
    },
    "analysis": {
        "maxLines": 800,
        "maxChars": 80000,
        "maxItems": 100,
        "evidencePerItem": 3,
        "allowRestricted": False,
        "restrictedPatterns": [],
    },
    "scan": {
        "windowLines": 9,
        "entityWindowLines": 24,
        "maxExamples": 5,
        "failClosed": True,
        "useDefaultLexicon": True,
        "ratingLexicon": [],
        "protectedPatterns": [],
    },
}


class AIAssistError(RuntimeError):
    """Base error exposed by the AI Assist subsystem."""


class AIAssistConfigurationError(AIAssistError):
    """Raised when the project AI Assist configuration is invalid."""


class AIAssistProviderError(AIAssistError):
    """Raised when the selected provider cannot complete a request."""


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = deepcopy(value)
    return merged


def load_ai_assist_config(project_config: dict[str, Any]) -> dict[str, Any]:
    raw = project_config.get("aiAssist", {})
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise AIAssistConfigurationError("aiAssist must be an object")

    config = _deep_merge(DEFAULT_AI_ASSIST_CONFIG, raw)
    provider = str(config.get("provider", "")).strip()
    model = str(config.get("model", "")).strip()
    effort = str(config.get("reasoningEffort", "")).strip()
    if not provider:
        raise AIAssistConfigurationError("aiAssist.provider is required")
    if not model:
        raise AIAssistConfigurationError("aiAssist.model is required")
    if not effort:
        raise AIAssistConfigurationError("aiAssist.reasoningEffort is required")

    config["provider"] = provider
    config["model"] = model
    config["reasoningEffort"] = effort
    config["timeoutSeconds"] = max(1, int(config.get("timeoutSeconds", 600)))
    return config


def get_provider_options(config: dict[str, Any]) -> dict[str, Any]:
    options_by_provider = config.get("providerOptions", {})
    if not isinstance(options_by_provider, dict):
        return {}
    options = options_by_provider.get(config["provider"], {})
    return deepcopy(options) if isinstance(options, dict) else {}
