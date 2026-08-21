from __future__ import annotations

import hashlib
import json
import os
from collections import Counter
from datetime import datetime, timezone
from typing import Any

import orjson

from GalTransl import CACHE_FOLDERNAME
from GalTransl.AIAssist.cache_editor import refresh_cache_entries, write_json_atomic
from GalTransl.AIAssist.config import (
    AIAssistConfigurationError,
    AIAssistProviderError,
    get_provider_options,
    load_ai_assist_config,
)
from GalTransl.AIAssist.providers import create_provider
from GalTransl.Utils import extract_control_substrings


AI_ASSIST_CACHE_DIR = ".ai_assist"
PREPROCESS_OVERRIDES_FILE = "preprocess_overrides.json"
AI_ASSIST_PLUGIN = "text_ai_assist_preprocess"


def _utcnow_text() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _stable_hash(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def preprocess_key(pre_src: str, speaker: Any) -> str:
    return _stable_hash({"pre_src": pre_src, "speaker": speaker})


def _current_translation(entry: dict[str, Any]) -> str:
    return str(
        entry.get("proofread_dst", "")
        or entry.get("proofread_zh", "")
        or entry.get("pre_dst", "")
        or entry.get("pre_zh", "")
    )


def _review_hash(filename: str, entry: dict[str, Any]) -> str:
    return _stable_hash(
        {
            "filename": filename,
            "index": entry.get("index", 0),
            "pre_src": entry.get("pre_src", "") or entry.get("pre_jp", ""),
            "post_src": entry.get("post_src", "") or entry.get("post_jp", ""),
            "translation": _current_translation(entry),
            "problem": entry.get("problem", ""),
        }
    )


def _safe_cache_filename(filename: str) -> str:
    normalized = str(filename or "").strip()
    if not normalized or normalized != os.path.basename(normalized):
        raise AIAssistConfigurationError(f"invalid cache filename: {filename!r}")
    if not normalized.endswith(".json"):
        raise AIAssistConfigurationError(f"AI Assist only supports JSON cache files: {filename!r}")
    return normalized


def _find_entry(entries: list[Any], index: int) -> tuple[int, dict[str, Any]] | None:
    for position, entry in enumerate(entries):
        if isinstance(entry, dict) and int(entry.get("index", -1)) == index:
            return position, entry
    return None


def _validate_suggestion(source_text: str, suggested_text: str) -> list[str]:
    errors: list[str] = []
    if not suggested_text.strip():
        errors.append("建議文字為空")
        return errors
    source_controls = Counter(extract_control_substrings(source_text))
    suggested_controls = Counter(extract_control_substrings(suggested_text))
    if source_controls != suggested_controls:
        errors.append("控制符集合與原文不一致")
    for newline in ("\r\n", "\\r\\n", "\\n"):
        if source_text.count(newline) != suggested_text.count(newline):
            errors.append(f"換行符 {newline!r} 數量與原文不一致")
    source_lf = source_text.replace("\r\n", "").count("\n")
    suggested_lf = suggested_text.replace("\r\n", "").count("\n")
    if source_lf != suggested_lf:
        errors.append("實際換行數量與原文不一致")
    return errors


def _output_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["items"],
        "properties": {
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": [
                        "selection_id",
                        "action",
                        "suggested_text",
                        "issue_codes",
                        "reason",
                    ],
                    "properties": {
                        "selection_id": {"type": "integer"},
                        "action": {
                            "type": "string",
                            "enum": ["keep", "replace", "human_review"],
                        },
                        "suggested_text": {"type": "string"},
                        "issue_codes": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                        "reason": {"type": "string"},
                    },
                },
            }
        },
    }


def _coerce_result_items(result: Any) -> list[Any]:
    """把推理型端點的自由形狀矯正回 items 清單。

    實測 MiniMax 等模型會無視 items 包裝，輪流回：
    - {"items": [...]}（標準）
    - {單一項目}（頂層直接是 item）
    - {"replace": {item}} / {"keep": [items]}（action 當包裝 key）
    - 其他 key 包裝的 item 清單
    只認含 selection_id 的物件；action key 包裝時把 action 補進 item。
    """
    if not isinstance(result, dict):
        return []
    items = result.get("items")
    if isinstance(items, list) and items:
        return items
    if "selection_id" in result:
        return [result]
    coerced: list[Any] = []
    for key, value in result.items():
        action = key if key in {"keep", "replace", "human_review"} else None
        candidates = value if isinstance(value, list) else [value]
        for candidate in candidates:
            if isinstance(candidate, dict) and "selection_id" in candidate:
                item = dict(candidate)
                if action is not None and "action" not in item:
                    item["action"] = action
                coerced.append(item)
    return coerced


def _system_prompt(mode: str, target_language: str) -> str:
    common = (
        "你是 GalTransl 的 AI Assist 審查器。你只根據輸入 JSON 工作，不使用工具或檔案。"
        "每個 selection_id 必須恰好回傳一次。保留人名、控制符、標記及換行；不確定時使用 human_review。"
        f"目標語言是 {target_language or '專案設定的目標語言'}。"
    )
    if mode == "preprocess":
        return common + (
            "你的任務是提出給主翻譯模型使用的來源預處理文字。只有在補足省略主客體、消除歧義或修正明確來源異常時才 replace；"
            "suggested_text 必須仍是來源語言，不得直接翻成目標語言。"
        )
    return common + (
        "你的任務是審查並修正目前譯文。只修正列出的問題與明顯語意錯誤，維持角色語氣與上下文一致。"
        "replace 時 suggested_text 必須是可直接作為校對譯文的完整文字。"
    )


class AIAssistService:
    def __init__(self, project_dir: str, project_config: dict[str, Any]) -> None:
        self.project_dir = os.path.abspath(project_dir)
        self.project_config = project_config
        self.config = load_ai_assist_config(project_config)

    def _ensure_enabled(self) -> None:
        if not bool(self.config.get("enabled", False)):
            raise AIAssistConfigurationError(
                "AI Assist is disabled; enable aiAssist.enabled in the project config"
            )

    def _provider(self):
        return create_provider(self.config, get_provider_options(self.config))

    async def status(self) -> dict[str, Any]:
        self._ensure_enabled()
        async with self._provider() as provider:
            return await provider.status()

    def _load_selection_payloads(
        self,
        selections: list[dict[str, Any]],
        *,
        mode: str,
    ) -> list[dict[str, Any]]:
        section = self.config[mode]
        max_items = max(1, int(section.get("maxItems", 50)))
        context_lines = max(0, min(8, int(section.get("contextLines", 2))))
        if not selections:
            raise AIAssistConfigurationError("at least one AI Assist selection is required")
        if len(selections) > max_items:
            raise AIAssistConfigurationError(
                f"too many AI Assist selections: {len(selections)}; maximum is {max_items}"
            )

        cache_dir = os.path.join(self.project_dir, CACHE_FOLDERNAME)
        loaded_files: dict[str, list[Any]] = {}
        payloads: list[dict[str, Any]] = []
        seen: set[tuple[str, int]] = set()
        for selection_id, selection in enumerate(selections):
            if not isinstance(selection, dict):
                raise AIAssistConfigurationError("AI Assist selections must be objects")
            filename = _safe_cache_filename(str(selection.get("filename", "")))
            try:
                index = int(selection.get("index"))
            except (TypeError, ValueError) as exc:
                raise AIAssistConfigurationError("AI Assist selection index must be an integer") from exc
            key = (filename, index)
            if key in seen:
                continue
            seen.add(key)
            if filename not in loaded_files:
                path = os.path.join(cache_dir, filename)
                if not os.path.isfile(path):
                    raise AIAssistConfigurationError(f"cache file not found: {filename}")
                with open(path, "rb") as stream:
                    value = orjson.loads(stream.read())
                if not isinstance(value, list):
                    raise AIAssistConfigurationError(f"invalid cache file: {filename}")
                loaded_files[filename] = value
            entries = loaded_files[filename]
            match = _find_entry(entries, index)
            if match is None:
                raise AIAssistConfigurationError(
                    f"cache entry not found: {filename}#{index}"
                )
            position, entry = match
            pre_src = str(entry.get("pre_src", "") or entry.get("pre_jp", ""))
            post_src = str(entry.get("post_src", "") or entry.get("post_jp", ""))
            current = _current_translation(entry)
            context: list[dict[str, Any]] = []
            start = max(0, position - context_lines)
            end = min(len(entries), position + context_lines + 1)
            for context_entry in entries[start:end]:
                if not isinstance(context_entry, dict) or context_entry is entry:
                    continue
                context.append(
                    {
                        "index": context_entry.get("index", 0),
                        "speaker": context_entry.get("name", ""),
                        "source": context_entry.get("post_src", "")
                        or context_entry.get("post_jp", "")
                        or context_entry.get("pre_src", "")
                        or context_entry.get("pre_jp", ""),
                        "translation": _current_translation(context_entry),
                    }
                )
            payloads.append(
                {
                    "selection_id": selection_id,
                    "filename": filename,
                    "index": index,
                    "speaker": entry.get("name", ""),
                    "pre_src": pre_src,
                    "post_src": post_src,
                    "current_translation": current,
                    "final_preview": entry.get("post_dst_preview", "")
                    or entry.get("post_zh_preview", ""),
                    "problem": entry.get("problem", ""),
                    "context": context,
                    "review_hash": _review_hash(filename, entry),
                    "preprocess_key": preprocess_key(pre_src, entry.get("name", "")),
                }
            )
        return payloads

    async def review(
        self,
        selections: list[dict[str, Any]],
        *,
        mode: str = "repair",
    ) -> dict[str, Any]:
        self._ensure_enabled()
        if mode not in {"repair", "preprocess"}:
            raise AIAssistConfigurationError("AI Assist mode must be repair or preprocess")
        payloads = self._load_selection_payloads(selections, mode=mode)
        section = self.config[mode]
        batch_size = max(1, min(50, int(section.get("batchSize", 12))))
        target_language = str(self.project_config.get("common", {}).get("language", ""))
        proposals: list[dict[str, Any]] = []

        async with self._provider() as provider:
            for offset in range(0, len(payloads), batch_size):
                batch = payloads[offset : offset + batch_size]
                public_items = [
                    {key: value for key, value in item.items() if key not in {"review_hash", "preprocess_key"}}
                    for item in batch
                ]
                result = await provider.generate_json(
                    system_prompt=_system_prompt(mode, target_language),
                    user_prompt=json.dumps(
                        {"mode": mode, "items": public_items},
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
                    output_schema=_output_schema(),
                )
                result_items = _coerce_result_items(result)
                by_id = {
                    item.get("selection_id"): item
                    for item in result_items
                    if isinstance(item, dict) and isinstance(item.get("selection_id"), int)
                }
                for original in batch:
                    returned = by_id.get(original["selection_id"])
                    if returned is None:
                        returned = {
                            "action": "human_review",
                            "suggested_text": "",
                            "issue_codes": [],
                            "reason": "AI provider 未回傳此項目",
                        }
                    raw_action = returned.get("action")
                    if raw_action is None and str(returned.get("suggested_text", "")).strip():
                        # 形狀矯正：推理型端點只回 suggested_text 未回 action → 視為 replace
                        # （後續仍受 suggested==baseline→keep 與控制符驗證把關）
                        raw_action = "replace"
                    action = str(raw_action or "human_review")
                    if action not in {"keep", "replace", "human_review"}:
                        action = "human_review"
                    suggested = str(returned.get("suggested_text", ""))
                    baseline = (
                        original["post_src"] if mode == "preprocess"
                        else original["current_translation"]
                    )
                    source_for_validation = original["pre_src"]
                    validation_errors = (
                        _validate_suggestion(source_for_validation, suggested)
                        if action == "replace"
                        else []
                    )
                    if action == "replace" and suggested == baseline:
                        action = "keep"
                    if validation_errors:
                        action = "human_review"
                    proposals.append(
                        {
                            "selectionId": original["selection_id"],
                            "mode": mode,
                            "filename": original["filename"],
                            "index": original["index"],
                            "speaker": original["speaker"],
                            "problem": original["problem"],
                            "sourceText": original["pre_src"],
                            "originalText": baseline,
                            "suggestedText": suggested,
                            "action": action,
                            "issueCodes": [
                                str(value) for value in returned.get("issue_codes", [])
                            ] if isinstance(returned.get("issue_codes", []), list) else [],
                            "reason": str(returned.get("reason", "")),
                            "validationErrors": validation_errors,
                            "reviewHash": original["review_hash"],
                            "preprocessKey": original["preprocess_key"],
                        }
                    )

        return {
            "provider": self.config["provider"],
            "model": self.config["model"],
            "reasoningEffort": self.config["reasoningEffort"],
            "mode": mode,
            "proposals": proposals,
        }

    def _enable_preprocess_plugin(self, config_name: str) -> None:
        config_path = os.path.join(self.project_dir, config_name)
        from yaml import safe_dump, safe_load

        with open(config_path, "r", encoding="utf-8") as stream:
            data = safe_load(stream) or {}
        plugin = data.setdefault("plugin", {})
        plugins = plugin.setdefault("textPlugins", [])
        if not isinstance(plugins, list):
            plugins = []
            plugin["textPlugins"] = plugins
        if AI_ASSIST_PLUGIN not in plugins:
            plugins.append(AI_ASSIST_PLUGIN)
            tmp_path = config_path + ".tmp"
            with open(tmp_path, "w", encoding="utf-8") as stream:
                safe_dump(
                    data,
                    stream,
                    allow_unicode=True,
                    default_flow_style=False,
                    sort_keys=False,
                )
            os.replace(tmp_path, config_path)

    def apply(
        self,
        proposals: list[dict[str, Any]],
        *,
        mode: str,
        config_name: str,
    ) -> dict[str, Any]:
        self._ensure_enabled()
        if mode not in {"repair", "preprocess"}:
            raise AIAssistConfigurationError("AI Assist mode must be repair or preprocess")
        if not isinstance(proposals, list) or not proposals:
            raise AIAssistConfigurationError("at least one AI Assist proposal is required")

        applied: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []
        if mode == "preprocess":
            assist_dir = os.path.join(
                self.project_dir, CACHE_FOLDERNAME, AI_ASSIST_CACHE_DIR
            )
            override_path = os.path.join(assist_dir, PREPROCESS_OVERRIDES_FILE)
            data: dict[str, Any] = {"version": 1, "overrides": {}}
            if os.path.isfile(override_path):
                try:
                    with open(override_path, "rb") as stream:
                        loaded = orjson.loads(stream.read())
                    if isinstance(loaded, dict):
                        data = loaded
                except Exception:
                    pass
            overrides = data.setdefault("overrides", {})
            if not isinstance(overrides, dict):
                overrides = {}
                data["overrides"] = overrides
            for proposal in proposals:
                if not isinstance(proposal, dict) or proposal.get("action") != "replace":
                    continue
                suggested = str(proposal.get("suggestedText", ""))
                source = str(proposal.get("sourceText", ""))
                speaker = proposal.get("speaker", "")
                key = str(proposal.get("preprocessKey", ""))
                if not key or key != preprocess_key(source, speaker):
                    skipped.append({"proposal": proposal, "reason": "stale preprocess fingerprint"})
                    continue
                errors = _validate_suggestion(source, suggested)
                if errors:
                    skipped.append({"proposal": proposal, "reason": "; ".join(errors)})
                    continue
                overrides[key] = {
                    "pre_src": source,
                    "speaker": speaker,
                    "post_src_override": suggested,
                    "reason": str(proposal.get("reason", "")),
                    "provider": self.config["provider"],
                    "model": self.config["model"],
                    "reasoning_effort": self.config["reasoningEffort"],
                    "updated_at": _utcnow_text(),
                }
                applied.append(
                    {"filename": proposal.get("filename"), "index": proposal.get("index")}
                )
            data["updated_at"] = _utcnow_text()
            write_json_atomic(override_path, data)
            if applied and bool(self.config["preprocess"].get("autoEnablePlugin", True)):
                self._enable_preprocess_plugin(config_name)
            return {
                "success": True,
                "mode": mode,
                "applied": applied,
                "skipped": skipped,
                "overrideFile": override_path,
            }

        cache_dir = os.path.join(self.project_dir, CACHE_FOLDERNAME)
        grouped: dict[str, list[dict[str, Any]]] = {}
        for proposal in proposals:
            if not isinstance(proposal, dict) or proposal.get("action") != "replace":
                continue
            filename = _safe_cache_filename(str(proposal.get("filename", "")))
            grouped.setdefault(filename, []).append(proposal)

        updated_files: list[str] = []
        for filename, file_proposals in grouped.items():
            path = os.path.join(cache_dir, filename)
            if not os.path.isfile(path):
                for proposal in file_proposals:
                    skipped.append({"proposal": proposal, "reason": "cache file not found"})
                continue
            with open(path, "rb") as stream:
                entries = orjson.loads(stream.read())
            if not isinstance(entries, list):
                continue
            changed = False
            for proposal in file_proposals:
                match = _find_entry(entries, int(proposal.get("index", -1)))
                if match is None:
                    skipped.append({"proposal": proposal, "reason": "cache entry not found"})
                    continue
                _, entry = match
                if _review_hash(filename, entry) != str(proposal.get("reviewHash", "")):
                    skipped.append({"proposal": proposal, "reason": "cache entry changed after review"})
                    continue
                if "TM-approved" in str(entry.get("proofread_by", "")):
                    skipped.append({"proposal": proposal, "reason": "TM-approved entry is protected"})
                    continue
                suggested = str(proposal.get("suggestedText", ""))
                source = str(entry.get("pre_src", "") or entry.get("pre_jp", ""))
                errors = _validate_suggestion(source, suggested)
                if errors:
                    skipped.append({"proposal": proposal, "reason": "; ".join(errors)})
                    continue
                entry["proofread_dst"] = suggested
                entry["proofread_by"] = (
                    f"AI Assist:{self.config['provider']}:{self.config['model']}:"
                    f"{self.config['reasoningEffort']}"
                )
                changed = True
                applied.append({"filename": filename, "index": entry.get("index", 0)})
            if changed:
                refreshed = refresh_cache_entries(
                    self.project_dir, config_name, entries
                )
                write_json_atomic(path, refreshed)
                updated_files.append(filename)
        return {
            "success": True,
            "mode": mode,
            "applied": applied,
            "skipped": skipped,
            "updatedFiles": updated_files,
        }
