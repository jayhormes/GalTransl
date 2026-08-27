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
            # 推理模型的 think 佔用 completion 額度；額度不足時 provider 會自動升級重試
            "maxTokens": 16384,
        },
    },
    "repair": {
        "batchSize": 12,
        "contextLines": 6,
        "sensitiveContextLines": 10,
        "maxItems": 50,
    },
    "preprocess": {
        "batchSize": 12,
        "contextLines": 6,
        "sensitiveContextLines": 10,
        "maxItems": 50,
        "autoEnablePlugin": True,
    },
    "analysis": {
        "maxLines": 800,
        "maxChars": 80000,
        "batchLines": 200,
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


def _normalize_openai_endpoint(endpoint: str) -> str:
    """與翻譯後端同語意：加不加 v1 都可以；/chat/completions 結尾則去掉再補 v1。"""
    endpoint = str(endpoint or "").strip().rstrip("/")
    if endpoint.endswith("/chat/completions"):
        endpoint = endpoint[: -len("/chat/completions")]
    if endpoint and not endpoint.endswith("/v1"):
        endpoint = endpoint + "/v1"
    return endpoint


def apply_backend_profile_to_ai_assist(
    project_config: dict[str, Any],
    profile: dict[str, Any],
    profile_name: str = "",
) -> dict[str, Any]:
    """把「翻譯後端設定」的 profile（backendSpecific 形狀）套到 aiAssist provider。

    讓 AI Assist 各功能可直接切換翻譯後端清單裡的端點（MiniMax/27B/9B 等）。
    AppServer（Codex 等 JSONL/stdio 工具）優先；其次 OpenAI-Compatible 取第一個
    token；最後 SakuraLLM 取第一個 endpoint。
    HTTP 端點覆蓋後 provider 固定為 openai-compatible；sendReasoningEffort
    以相容性優先關閉（本地與混合端點都吃純文字 JSON 解析）。
    """
    if not isinstance(profile, dict):
        raise AIAssistConfigurationError("backend profile must be an object")

    app_server = profile.get("AppServer")
    if isinstance(app_server, dict) and str(app_server.get("command", "") or "").strip():
        merged = deepcopy(project_config)
        ai_section = merged.get("aiAssist")
        ai_section = deepcopy(ai_section) if isinstance(ai_section, dict) else {}
        ai_section["provider"] = "app-server"
        model = str(app_server.get("model", "") or "").strip()
        if model:
            ai_section["model"] = model
        effort = str(app_server.get("reasoningEffort", "") or "").strip()
        if effort:
            ai_section["reasoningEffort"] = effort
        options = ai_section.setdefault("providerOptions", {})
        if not isinstance(options, dict):
            options = {}
            ai_section["providerOptions"] = options
        raw_args = app_server.get("args", [])
        options["app-server"] = {
            "command": str(app_server.get("command")).strip(),
            "args": [str(a).strip() for a in raw_args if str(a).strip()]
            if isinstance(raw_args, list)
            else [],
            "transport": "stdio",
            "validateModel": bool(app_server.get("validateModel", True)),
        }
        merged["aiAssist"] = ai_section
        return merged

    endpoint = ""
    api_key = ""
    model = ""
    oc = profile.get("OpenAI-Compatible")
    if isinstance(oc, dict):
        tokens = oc.get("tokens")
        if isinstance(tokens, list) and tokens and isinstance(tokens[0], dict):
            endpoint = str(tokens[0].get("endpoint", "")).strip()
            api_key = str(tokens[0].get("token", "")).strip()
            model = str(tokens[0].get("modelName", "")).strip()
    if not endpoint:
        sakura = profile.get("SakuraLLM")
        if isinstance(sakura, dict):
            endpoints = sakura.get("endpoints")
            if isinstance(endpoints, list) and endpoints:
                endpoint = str(endpoints[0] or "").strip()
                api_key = "sakura"
                model = str(sakura.get("rewriteModelName", "") or "").strip() or "sakura"
    if not endpoint:
        raise AIAssistConfigurationError(
            f"backend profile has no usable endpoint: {profile_name or 'inline'}"
        )
    merged = deepcopy(project_config)
    ai_section = merged.get("aiAssist")
    if not isinstance(ai_section, dict):
        ai_section = {}
    ai_section = deepcopy(ai_section)
    ai_section["provider"] = "openai-compatible"
    ai_section["model"] = model or ai_section.get("model") or "default"
    options = ai_section.setdefault("providerOptions", {})
    if not isinstance(options, dict):
        options = {}
        ai_section["providerOptions"] = options
    new_oc: dict[str, Any] = {
        "endpoint": _normalize_openai_endpoint(endpoint),
        "apiKey": api_key or "local",
        # schema 優先（llama.cpp 轉 grammar、MiniMax 收斂答案段）；
        # 不支援 response_format 的端點由 provider 自動退回無格式重試
        "responseFormat": True,
        "sendReasoningEffort": False,
    }
    prior_oc = options.get("openai-compatible")
    if isinstance(prior_oc, dict) and "maxTokens" in prior_oc:
        # 專案 YAML 自訂過的額度不被 profile 覆蓋掉
        new_oc["maxTokens"] = prior_oc["maxTokens"]
    options["openai-compatible"] = new_oc
    merged["aiAssist"] = ai_section
    return merged


def get_provider_options(config: dict[str, Any]) -> dict[str, Any]:
    options_by_provider = config.get("providerOptions", {})
    if not isinstance(options_by_provider, dict):
        return {}
    options = options_by_provider.get(config["provider"], {})
    return deepcopy(options) if isinstance(options, dict) else {}
