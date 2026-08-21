from __future__ import annotations

import asyncio
import csv
import hashlib
import json
import os
import re
import threading
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Callable

import orjson
from yaml import safe_dump, safe_load

from GalTransl import CACHE_FOLDERNAME
from GalTransl.AIAssist.cache_editor import write_json_atomic
from GalTransl.AIAssist.config import (
    AIAssistConfigurationError,
    get_provider_options,
    load_ai_assist_config,
)
from GalTransl.AIAssist.corpus import CorpusLine, ProjectCorpus, load_project_corpus
from GalTransl.AIAssist.job_status import AIAssistBackgroundJob
from GalTransl.AIAssist.providers import create_provider
from GalTransl.Dictionary import split_gpt_dictionary_targets


ARTIFACT_TYPES = ("address", "pov", "route", "dictionary")
ARTIFACT_LABELS = {
    "address": "稱呼表",
    "pov": "視角表",
    "route": "路線圖",
    "dictionary": "字典池",
}
ARTIFACT_DESCRIPTIONS = {
    "address": "從說話者、稱呼語與上下文草擬說話者→被稱呼者矩陣。",
    "pov": "按劇本檔案草擬主要視角、性別與備註。",
    "route": "將劇本檔案分配到路線，並草擬每條路線摘要。",
    "dictionary": "抽取專名與固定搭配，草擬譯前、GPT 或譯後字典候選。",
}


class ProjectAnalysisStopped(Exception):
    pass

_DEFAULT_RESTRICTED_PATTERNS = (
    r"セックス|性交|性器|陰茎|膣|挿入|射精|中出し|精液|絶頂|オーガズム",
    r"強姦|レイプ|凌辱|輪姦|売春|援交|痴漢",
)
_TERM_PATTERN = re.compile(r"[一-龯々〆ヵヶ]{2,10}|[ァ-ヴー]{2,20}")
_ADDRESS_SUFFIX = re.compile(
    r"(さん|くん|君|ちゃん|様|さま|先輩|先生|教授|師匠|殿|嬢|お姉(?:さん|ちゃん)|お兄(?:さん|ちゃん))"
)


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _stable_id(artifact: str, value: Any, evidence: Any) -> str:
    raw = json.dumps(
        {"artifact": artifact, "value": value, "evidence": evidence},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


def _evidence_schema() -> dict[str, Any]:
    return {
        "type": "array",
        "items": {
            "type": "object",
            "additionalProperties": False,
            "required": ["filename", "index", "text"],
            "properties": {
                "filename": {"type": "string"},
                "index": {"type": "integer"},
                "text": {"type": "string"},
            },
        },
    }


def _common_item(properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": required + ["confidence", "reason", "evidence"],
        "properties": {
            **properties,
            "confidence": {"type": "number"},
            "reason": {"type": "string"},
            "evidence": _evidence_schema(),
        },
    }


def artifact_output_schema(artifact: str) -> dict[str, Any]:
    if artifact == "address":
        item = _common_item(
            {
                "speaker": {"type": "string"},
                "addressee": {"type": "string"},
                "allowed": {"type": "array", "items": {"type": "string"}},
            },
            ["speaker", "addressee", "allowed"],
        )
    elif artifact == "pov":
        item = _common_item(
            {
                "filename": {"type": "string"},
                "pov": {"type": "string"},
                "gender": {"type": "string"},
                "note": {"type": "string"},
            },
            ["filename", "pov", "gender", "note"],
        )
    elif artifact == "route":
        item = _common_item(
            {
                "route": {"type": "string"},
                "files": {"type": "array", "items": {"type": "string"}},
                "summary": {"type": "string"},
            },
            ["route", "files", "summary"],
        )
    elif artifact == "dictionary":
        item = _common_item(
            {
                "source": {"type": "string"},
                "target": {"type": "string"},
                "category": {"type": "string", "enum": ["gpt", "pre", "post"]},
                "note": {"type": "string"},
            },
            ["source", "target", "category", "note"],
        )
    else:
        raise AIAssistConfigurationError(f"unsupported AI Assist artifact: {artifact}")
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["items"],
        "properties": {"items": {"type": "array", "items": item}},
    }


def _artifact_instruction(artifact: str) -> str:
    if artifact == "address":
        return (
            "找出有明確原文證據的角色稱呼關係。speaker 是說話者，addressee 是被稱呼角色的錨點名，"
            "allowed 是譯文中允許出現的完整稱呼形式。speaker、addressee 與 allowed 一律使用 "
            "target_language 的翻譯後形式，因為稱呼檢查器檢查的是譯文。日文敬稱必須轉為 "
            "target_language 的慣用稱呼（例：香織さん→香織小姐、田中くん→田中同學、ちゃん暱稱→小◯◯、"
            "先輩→學長／前輩），不得原樣保留さん・くん・ちゃん・様等日文敬稱，也不得以「字幕慣例」為由保留。"
            "只有在角色名字本身的譯法不確定時，才可暫用來源寫法，並降低 confidence 且在 reason 說明。"
            "不得只憑常識猜測關係。"
        )
    if artifact == "pov":
        return (
            "逐檔案判斷主要敘事視角。pov 填角色名或旁白，gender 使用男/女/未知，"
            "不確定時降低 confidence 並在 note 說明。"
        )
    if artifact == "route":
        return (
            "依檔名、角色與劇情連續性分組路線。每個檔案最多屬於一條路線；summary 應精簡、"
            "以 target_language 撰寫，並可直接作為翻譯 prompt 的劇情背景。"
        )
    return (
        "只提出值得跨句固定的專名、術語或固定搭配。category=gpt 用於翻譯提示，pre/post 只限"
        "確定性的機械替換；target 應符合 target_language。避免常見詞、完整句子與無證據猜測。"
    )


def _coerce_candidate_items(result: Any) -> list[Any]:
    """從模型回應中取出候選列表，容忍常見的形狀偏差：

    1. 標準形：{"items": [...]}
    2. 推理型端點無視包裝、直接回單一候選物件（帶 evidence）
    3. items 被裝進自創的 key（addresses / candidates / relations…）——
       全物件裡恰好只有一個「dict 列表」時就用它
    """
    if not isinstance(result, dict):
        return []
    raw_items = result.get("items", [])
    if not raw_items and "evidence" in result:
        raw_items = [result]
    if not raw_items:
        dict_lists = [
            value
            for value in result.values()
            if isinstance(value, list)
            and value
            and all(isinstance(entry, dict) for entry in value)
        ]
        if len(dict_lists) == 1:
            raw_items = dict_lists[0]
    return raw_items if isinstance(raw_items, list) else []


def _restricted_regex(config: dict[str, Any]) -> re.Pattern[str]:
    # 政策 B 統一：復用文本掃描的完整 R18 詞表（含擬聲詞），
    # 避免預分析用較稀疏的詞表把 R 行放行上雲
    from GalTransl.AIAssist.scan import DEFAULT_RATING_LEXICON

    configured = config.get("restrictedPatterns", [])
    patterns = list(_DEFAULT_RESTRICTED_PATTERNS) + [DEFAULT_RATING_LEXICON]
    if isinstance(configured, list):
        patterns.extend(str(item) for item in configured if str(item).strip())
    try:
        return re.compile("|".join(f"(?:{item})" for item in patterns))
    except re.error as exc:
        raise AIAssistConfigurationError(f"invalid restrictedPatterns regex: {exc}") from exc


def _sample_corpus(
    corpus: ProjectCorpus,
    config: dict[str, Any],
    *,
    allow_restricted: bool,
) -> tuple[list[CorpusLine], int]:
    regex = _restricted_regex(config)
    available: list[CorpusLine] = []
    restricted = 0
    for line in corpus.lines:
        if not allow_restricted and regex.search(line.text):
            restricted += 1
            continue
        available.append(line)
    if not available:
        raise AIAssistConfigurationError(
            "all corpus lines were excluded by the local restricted-content prefilter"
        )
    max_lines = max(1, int(config.get("maxLines", 800)))
    max_chars = max(1000, int(config.get("maxChars", 80000)))
    by_file: dict[str, list[CorpusLine]] = {}
    for line in available:
        by_file.setdefault(line.filename, []).append(line)
    quota = max(1, max_lines // max(1, len(by_file)))
    chosen: list[CorpusLine] = []
    seen: set[tuple[str, int]] = set()
    for filename in sorted(by_file):
        file_lines = by_file[filename]
        if len(file_lines) <= quota:
            candidates = file_lines
        else:
            step = len(file_lines) / quota
            candidates = [file_lines[min(len(file_lines) - 1, int(i * step))] for i in range(quota)]
        for line in candidates:
            key = (line.filename, line.index)
            if key not in seen:
                chosen.append(line)
                seen.add(key)
    if len(chosen) < max_lines:
        for line in available:
            key = (line.filename, line.index)
            if key in seen:
                continue
            chosen.append(line)
            seen.add(key)
            if len(chosen) >= max_lines:
                break
    result: list[CorpusLine] = []
    char_count = 0
    for line in chosen:
        size = len(line.text) + len(line.filename) + 40
        if result and char_count + size > max_chars:
            break
        result.append(line)
        char_count += size
    return result, restricted


def _term_candidates(lines: list[CorpusLine]) -> list[dict[str, Any]]:
    counts: dict[str, int] = {}
    example: dict[str, dict[str, Any]] = {}
    for line in lines:
        for term in _TERM_PATTERN.findall(line.text):
            if len(term) < 2:
                continue
            counts[term] = counts.get(term, 0) + 1
            example.setdefault(term, line.public())
    ranked = sorted(counts.items(), key=lambda item: (-item[1], -len(item[0]), item[0]))
    return [
        {"term": term, "count": count, "example": example[term]}
        for term, count in ranked[:160]
        if count >= 2
    ]


def _file_stats(lines: list[CorpusLine]) -> list[dict[str, Any]]:
    stats: dict[str, dict[str, Any]] = {}
    for line in lines:
        item = stats.setdefault(
            line.filename,
            {"filename": line.filename, "line_count": 0, "narration_count": 0, "speakers": {}},
        )
        item["line_count"] += 1
        names = line.speaker if isinstance(line.speaker, list) else ([line.speaker] if line.speaker else [])
        if not names:
            item["narration_count"] += 1
        for name in names:
            speakers = item["speakers"]
            speakers[name] = speakers.get(name, 0) + 1
    return [stats[key] for key in sorted(stats)]


def _address_candidates(
    lines: list[CorpusLine],
    speaker_counts: dict[str, int],
) -> list[dict[str, Any]]:
    candidates: dict[tuple[str, str, str], dict[str, Any]] = {}
    names = [name for name in speaker_counts if name]
    for line in lines:
        speakers = line.speaker if isinstance(line.speaker, list) else ([line.speaker] if line.speaker else ["獨白"])
        for addressee in names:
            start = 0
            while True:
                position = line.text.find(addressee, start)
                if position < 0:
                    break
                suffix_match = _ADDRESS_SUFFIX.match(line.text, position + len(addressee))
                rendered = addressee + (suffix_match.group(1) if suffix_match else "")
                for speaker in speakers:
                    key = (speaker, addressee, rendered)
                    candidate = candidates.setdefault(
                        key,
                        {
                            "speaker": speaker,
                            "addressee": addressee,
                            "observed": rendered,
                            "count": 0,
                            "example": line.public(),
                        },
                    )
                    candidate["count"] += 1
                start = position + len(addressee)
    return sorted(
        candidates.values(),
        key=lambda item: (-int(item["count"]), str(item["speaker"]), str(item["addressee"])),
    )[:160]


def _authoritative_evidence(
    raw: Any,
    line_map: dict[tuple[str, int], CorpusLine],
    limit: int,
) -> list[dict[str, Any]]:
    evidence: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    if not isinstance(raw, list):
        return evidence
    for item in raw:
        if not isinstance(item, dict):
            continue
        try:
            key = (str(item.get("filename", "")), int(item.get("index")))
        except (TypeError, ValueError):
            continue
        line = line_map.get(key)
        if line is None or key in seen:
            continue
        evidence.append({"filename": line.filename, "index": line.index, "text": line.text})
        seen.add(key)
        if len(evidence) >= limit:
            break
    return evidence


def _value_from_raw(artifact: str, raw: dict[str, Any]) -> dict[str, Any]:
    if artifact == "address":
        return {
            "speaker": str(raw.get("speaker", "")).strip(),
            "addressee": str(raw.get("addressee", "")).strip(),
            "allowed": [str(item).strip() for item in raw.get("allowed", []) if str(item).strip()]
            if isinstance(raw.get("allowed"), list) else [],
        }
    if artifact == "pov":
        return {
            "filename": str(raw.get("filename", "")).strip(),
            "pov": str(raw.get("pov", "")).strip(),
            "gender": str(raw.get("gender", "")).strip(),
            "note": str(raw.get("note", "")).strip(),
        }
    if artifact == "route":
        return {
            "route": str(raw.get("route", "")).strip(),
            "files": [str(item).strip() for item in raw.get("files", []) if str(item).strip()]
            if isinstance(raw.get("files"), list) else [],
            "summary": str(raw.get("summary", "")).strip(),
        }
    return {
        "source": str(raw.get("source", "")).strip(),
        "target": str(raw.get("target", "")).strip(),
        "category": str(raw.get("category", "gpt")).strip().lower(),
        "note": str(raw.get("note", "")).strip(),
    }


def _validate_value(
    artifact: str,
    value: dict[str, Any],
    corpus: ProjectCorpus,
) -> list[str]:
    errors: list[str] = []
    if artifact == "address":
        if not value.get("speaker") or not value.get("addressee") or not value.get("allowed"):
            errors.append("稱呼提案缺少說話者、被稱呼者或允許稱呼")
    elif artifact == "pov":
        if value.get("filename") not in corpus.files:
            errors.append("視角提案的檔名不在目前輸入 corpus")
        if not value.get("pov"):
            errors.append("視角提案缺少主要視角")
    elif artifact == "route":
        if not value.get("route") or not value.get("files"):
            errors.append("路線提案缺少路線名稱或檔案")
        unknown = sorted(set(value.get("files", [])) - set(corpus.files))
        if unknown:
            errors.append(f"路線提案包含未知檔案：{', '.join(unknown)}")
    else:
        if not value.get("source") or not value.get("target"):
            errors.append("字典提案缺少來源詞或目標詞")
        if value.get("category") not in {"gpt", "pre", "post"}:
            errors.append("字典分類必須是 gpt、pre 或 post")
        if value.get("category") == "gpt" and value.get("target"):
            if not split_gpt_dictionary_targets(str(value["target"])):
                errors.append("GPT 字典目標的 / 候選分隔符不可產生空候選")
        source = str(value.get("source", ""))
        if source and not any(source in line.text for line in corpus.lines):
            errors.append("字典來源詞未出現在目前輸入 corpus")
    return errors


class ProjectAnalysisService:
    def __init__(
        self,
        project_dir: str,
        project_config: dict[str, Any],
        config_name: str = "config.yaml",
    ) -> None:
        self.project_dir = os.path.abspath(project_dir)
        self.project_config = project_config
        self.config_name = config_name
        self.config = load_ai_assist_config(project_config)
        self.analysis_config = self.config.get("analysis", {})

    def _ensure_enabled(self) -> None:
        if not bool(self.config.get("enabled", False)):
            raise AIAssistConfigurationError(
                "AI Assist is disabled; enable aiAssist.enabled in the project config"
            )

    def _draft_path(self, artifact: str) -> str:
        return os.path.join(
            self.project_dir,
            CACHE_FOLDERNAME,
            ".ai_assist",
            "drafts",
            f"{artifact}.json",
        )

    def _read_draft(self, artifact: str) -> dict[str, Any] | None:
        path = self._draft_path(artifact)
        if not os.path.isfile(path):
            return None
        try:
            with open(path, "rb") as stream:
                value = orjson.loads(stream.read())
            return value if isinstance(value, dict) else None
        except Exception:
            return None

    def list_drafts(self) -> dict[str, Any]:
        artifacts = []
        for artifact in ARTIFACT_TYPES:
            draft = self._read_draft(artifact)
            artifacts.append(
                {
                    "type": artifact,
                    "label": ARTIFACT_LABELS[artifact],
                    "description": ARTIFACT_DESCRIPTIONS[artifact],
                    "draft": draft,
                }
            )
        return {
            "enabled": bool(self.config.get("enabled", False)),
            "artifacts": artifacts,
        }

    async def generate(
        self,
        artifact: str,
        *,
        allow_restricted: bool = False,
        progress_callback: Callable[[int, int, str, str], None] | None = None,
        stop_event: threading.Event | None = None,
    ) -> dict[str, Any]:
        def report(completed: int, total: int, stage: str, current: str = "") -> None:
            if progress_callback is not None:
                progress_callback(completed, total, stage, current)

        def ensure_not_stopped() -> None:
            if stop_event is not None and stop_event.is_set():
                raise ProjectAnalysisStopped("專案預分析已由使用者停止")

        self._ensure_enabled()
        if artifact not in ARTIFACT_TYPES:
            raise AIAssistConfigurationError(f"unsupported AI Assist artifact: {artifact}")
        configured_allow = bool(self.analysis_config.get("allowRestricted", False))
        if allow_restricted and not configured_allow:
            raise AIAssistConfigurationError(
                "R-rated corpus upload is disabled by aiAssist.analysis.allowRestricted"
            )
        ensure_not_stopped()
        report(0, 4, "載入專案語料")
        corpus = load_project_corpus(self.project_dir, self.config_name)
        report(1, 4, "建立分析樣本", f"{len(corpus.files)} 個檔案、{len(corpus.lines)} 行")
        ensure_not_stopped()
        sample, restricted_count = _sample_corpus(
            corpus,
            self.analysis_config,
            allow_restricted=allow_restricted,
        )
        max_items = max(1, int(self.analysis_config.get("maxItems", 100)))
        common_config = self.project_config.get("common", {})
        target_language = (
            str(common_config.get("language", "zh-cn"))
            if isinstance(common_config, dict)
            else "zh-cn"
        )
        context: dict[str, Any] = {
            "artifact": artifact,
            "target_language": target_language,
            "files": corpus.files,
            "speaker_counts": corpus.speaker_counts,
            "lines": [line.public() for line in sample],
            "maximum_items": max_items,
            "rule_file_stats": _file_stats(sample),
        }
        if artifact == "address":
            context["rule_address_candidates"] = _address_candidates(
                sample, corpus.speaker_counts
            )
        if artifact == "dictionary":
            context["rule_term_candidates"] = _term_candidates(sample)
        ensure_not_stopped()
        system_prompt = (
            "你是遊戲翻譯專案的預分析助手：從提供的劇本原文 JSON 整理翻譯開工前需要的專案資料"
            "（稱呼關係、敘事視角、路線分組或術語表）。這是草稿階段，你的輸出不會直接修改任何檔案，"
            "之後會經人工逐項審核。只根據提供的 corpus JSON 工作；"
            "所有提案都必須附上 corpus 中可核對的 filename/index 證據。"
            "資料不足時少提案，不得虛構角色、檔案或術語。"
            + _artifact_instruction(artifact)
        )
        # 分批送出：單發數百行的巨型 turn 在高階模型（max effort）上會磨非常久，
        # 且完全沒有進度回饋；分批後每批一個 turn、批次級進度可見、可中途停止。
        batch_lines = max(10, int(self.analysis_config.get("batchLines", 200)))
        batches = [sample[i : i + batch_lines] for i in range(0, len(sample), batch_lines)] or [[]]
        raw_candidates: list[Any] = []
        batch_results: list[Any] = []
        async with create_provider(
            self.config, get_provider_options(self.config)
        ) as provider:
            for batch_index, batch in enumerate(batches):
                ensure_not_stopped()
                report(
                    2 + batch_index,
                    2 + len(batches) + 1,
                    f"等待 AI 模型回應（批次 {batch_index + 1}/{len(batches)}）",
                    f"{len(batch)} 行；已累計 {len(raw_candidates)} 項候選",
                )
                batch_context = dict(context)
                batch_context["lines"] = [line.public() for line in batch]
                batch_context["rule_file_stats"] = _file_stats(batch)
                if artifact == "address":
                    batch_context["rule_address_candidates"] = _address_candidates(
                        batch, corpus.speaker_counts
                    )
                if artifact == "dictionary":
                    batch_context["rule_term_candidates"] = _term_candidates(batch)
                request_task = asyncio.create_task(
                    provider.generate_json(
                        system_prompt=system_prompt,
                        user_prompt=json.dumps(
                            batch_context, ensure_ascii=False, separators=(",", ":")
                        ),
                        output_schema=artifact_output_schema(artifact),
                    )
                )
                while not request_task.done():
                    if stop_event is not None and stop_event.is_set():
                        request_task.cancel()
                        await asyncio.gather(request_task, return_exceptions=True)
                        raise ProjectAnalysisStopped("專案預分析已由使用者停止")
                    await asyncio.wait({request_task}, timeout=0.2)
                result = await request_task
                batch_results.append(result)
                raw_items = _coerce_candidate_items(result)
                if isinstance(raw_items, list):
                    raw_candidates.extend(raw_items)
        # 跨批去重（同 value 內容只留第一次出現），再套 maxItems 上限
        seen_values: set[str] = set()
        deduped: list[Any] = []
        for raw in raw_candidates:
            if not isinstance(raw, dict):
                continue
            key = json.dumps(_value_from_raw(artifact, raw), ensure_ascii=False, sort_keys=True)
            if key in seen_values:
                continue
            seen_values.add(key)
            deduped.append(raw)
        candidates = deduped[:max_items]
        if not candidates:
            # 解析成功但沒有可用 items：把原始回應留底，才有辦法診斷模型到底回了什麼
            debug_path = self._draft_path(artifact) + ".debug.json"
            write_json_atomic(
                debug_path,
                {
                    "note": "AI 回應可解析為 JSON，但找不到可用的 items；各批次原始回應如下",
                    "createdAt": _utcnow(),
                    "batchCount": len(batches),
                    "rawResults": batch_results,
                },
            )
        total_units = 2 + len(batches) + 1 + len(candidates)
        base_units = 2 + len(batches)
        report(base_units, total_units, "驗證 AI 候選", f"{len(candidates)} 項")
        line_map = {(line.filename, line.index): line for line in corpus.lines}
        evidence_limit = max(1, int(self.analysis_config.get("evidencePerItem", 3)))
        items: list[dict[str, Any]] = []
        for position, raw in enumerate(candidates):
            ensure_not_stopped()
            report(base_units + 1 + position, total_units, "驗證 AI 候選", f"{position + 1} / {len(candidates)}")
            if not isinstance(raw, dict):
                continue
            value = _value_from_raw(artifact, raw)
            evidence = _authoritative_evidence(raw.get("evidence"), line_map, evidence_limit)
            errors = _validate_value(artifact, value, corpus)
            if not evidence:
                errors.append("提案沒有可在目前 corpus 驗證的證據")
            try:
                confidence = min(1.0, max(0.0, float(raw.get("confidence", 0))))
            except (TypeError, ValueError):
                confidence = 0.0
            item = {
                "id": _stable_id(artifact, value, evidence),
                "status": "human_review" if errors else "pending",
                "confidence": confidence,
                "reason": str(raw.get("reason", "")),
                "evidence": evidence,
                "value": value,
                "validationErrors": errors,
            }
            items.append(item)
        ensure_not_stopped()
        report(3 + len(candidates), total_units, "保存預分析草稿", ARTIFACT_LABELS[artifact])
        draft = {
            "version": 1,
            "artifact": artifact,
            "label": ARTIFACT_LABELS[artifact],
            "sourceHash": corpus.source_hash,
            "createdAt": _utcnow(),
            "provider": self.config["provider"],
            "model": self.config["model"],
            "reasoningEffort": self.config["reasoningEffort"],
            "stats": {
                "totalLines": len(corpus.lines),
                "sampledLines": len(sample),
                "restrictedSkipped": restricted_count,
                "loaderErrors": corpus.errors,
            },
            "items": items,
        }
        write_json_atomic(self._draft_path(artifact), draft)
        report(total_units, total_units, "完成", f"{len(items)} 項草稿")
        return draft

    def _write_csv(self, path: str, rows: list[list[Any]]) -> None:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", newline="", encoding="utf-8-sig") as stream:
            csv.writer(stream).writerows(rows)
        os.replace(tmp, path)

    def _read_csv_rows(
        self,
        path: str,
        encodings: tuple[str, ...] = ("utf-8-sig",),
    ) -> list[list[str]]:
        last_error: Exception | None = None
        for encoding in encodings:
            try:
                with open(path, newline="", encoding=encoding) as stream:
                    return list(csv.reader(stream))
            except Exception as exc:
                last_error = exc
        raise AIAssistConfigurationError(
            f"cannot safely read existing CSV before merge: {path}: {last_error}"
        )

    def _load_project_yaml(self) -> dict[str, Any]:
        path = os.path.join(self.project_dir, self.config_name)
        with open(path, "r", encoding="utf-8") as stream:
            value = safe_load(stream) or {}
        if not isinstance(value, dict):
            raise AIAssistConfigurationError("project config must be a YAML object")
        return value

    def _save_project_yaml(self, value: dict[str, Any]) -> None:
        path = os.path.join(self.project_dir, self.config_name)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as stream:
            safe_dump(value, stream, allow_unicode=True, sort_keys=False)
        os.replace(tmp, path)

    def _publish_address(self, items: list[dict[str, Any]]) -> str:
        path = os.path.join(self.project_dir, "稱呼表.csv")
        columns: list[str] = []
        table: dict[str, dict[str, str]] = {}
        if os.path.isfile(path):
            rows = self._read_csv_rows(path, ("utf-8-sig", "cp950"))
            if rows:
                columns = [str(value) for value in rows[0][1:] if str(value).strip()]
                for row in rows[1:]:
                    if not row or not str(row[0]).strip():
                        continue
                    table[str(row[0]).strip()] = {
                        column: str(row[idx + 1]).strip() if idx + 1 < len(row) else ""
                        for idx, column in enumerate(columns)
                    }
        for item in items:
            value = item["value"]
            speaker = value["speaker"]
            addressee = value["addressee"]
            if addressee not in columns:
                columns.append(addressee)
            table.setdefault(speaker, {})[addressee] = "/".join(value["allowed"])
        rows: list[list[Any]] = [["說話者", *columns]]
        for speaker, values in table.items():
            rows.append([speaker, *[values.get(column, "") for column in columns]])
        self._write_csv(path, rows)

        config = self._load_project_yaml()
        plugin = config.setdefault("plugin", {})
        text_plugins = plugin.setdefault("textPlugins", [])
        if not isinstance(text_plugins, list):
            text_plugins = []
            plugin["textPlugins"] = text_plugins
        if "text_speaker_address_check" not in text_plugins:
            text_plugins.append("text_speaker_address_check")
        settings = plugin.setdefault("text_speaker_address_check", {})
        if isinstance(settings, dict):
            settings["matrix_file"] = "稱呼表.csv"
        self._save_project_yaml(config)
        return path

    def _publish_pov(self, items: list[dict[str, Any]]) -> str:
        path = os.path.join(self.project_dir, "视角表.csv")
        table: dict[str, list[str]] = {}
        if os.path.isfile(path):
            for row in self._read_csv_rows(path):
                if not row or str(row[0]).strip().startswith(("#", "//", "文件名")):
                    continue
                table[str(row[0]).strip()] = [
                    str(row[idx]).strip() if idx < len(row) else "" for idx in range(1, 4)
                ]
        for item in items:
            value = item["value"]
            table[value["filename"]] = [value["pov"], value["gender"], value["note"]]
        rows: list[list[Any]] = [["文件名", "視角", "性別", "備註"]]
        rows.extend([[filename, *values] for filename, values in sorted(table.items())])
        self._write_csv(path, rows)
        return path

    def _publish_route(self, items: list[dict[str, Any]]) -> str:
        path = os.path.join(self.project_dir, "路线图.json")
        data: dict[str, Any] = {"_說明": [], "文件归属": {}, "节点剧情": {}}
        if os.path.isfile(path):
            try:
                with open(path, "rb") as stream:
                    loaded = orjson.loads(stream.read())
                if isinstance(loaded, dict):
                    data.update(loaded)
                else:
                    raise AIAssistConfigurationError("existing 路线图.json must be an object")
            except AIAssistConfigurationError:
                raise
            except Exception as exc:
                raise AIAssistConfigurationError(
                    f"cannot safely read existing 路线图.json before merge: {exc}"
                ) from exc
        files = data.setdefault("文件归属", {})
        plots = data.setdefault("节点剧情", {})
        if not isinstance(files, dict):
            files = {}
            data["文件归属"] = files
        if not isinstance(plots, dict):
            plots = {}
            data["节点剧情"] = plots
        for item in items:
            value = item["value"]
            route = value["route"]
            plots[route] = value["summary"]
            for filename in value["files"]:
                files[filename] = route
        write_json_atomic(path, data)
        return path

    def _dictionary_target(self, category: str, config: dict[str, Any]) -> tuple[str, str]:
        list_key = {"gpt": "gpt.dict", "pre": "preDict", "post": "postDict"}[category]
        default_name = {
            "gpt": "AI_Assist_專案GPT字典.txt",
            "pre": "AI_Assist_專案字典_譯前.txt",
            "post": "AI_Assist_專案字典_譯後.txt",
        }[category]
        dict_cfg = config.setdefault("dictionary", {})
        values = dict_cfg.setdefault(list_key, [])
        if not isinstance(values, list):
            values = []
            dict_cfg[list_key] = values
        for configured in values:
            text = str(configured)
            if text.startswith("(project_dir)"):
                name = text.replace("(project_dir)", "", 1).lstrip("/\\")
                if name and os.path.basename(name) == name:
                    return name, text
        marker = f"(project_dir){default_name}"
        values.append(marker)
        return default_name, marker

    def _publish_dictionary(self, items: list[dict[str, Any]]) -> list[str]:
        config = self._load_project_yaml()
        grouped: dict[str, list[dict[str, Any]]] = {"gpt": [], "pre": [], "post": []}
        for item in items:
            grouped[item["value"]["category"]].append(item)
        paths: list[str] = []
        for category, category_items in grouped.items():
            if not category_items:
                continue
            filename, _ = self._dictionary_target(category, config)
            path = os.path.join(self.project_dir, filename)
            existing_lines: list[str] = []
            existing_by_source: dict[str, int] = {}
            if os.path.isfile(path):
                with open(path, "r", encoding="utf-8") as stream:
                    existing_lines = stream.read().splitlines()
                for idx, line in enumerate(existing_lines):
                    if not line.strip() or line.lstrip().startswith(("#", "//")):
                        continue
                    source = line.split("\t", 1)[0].strip()
                    if source:
                        existing_by_source[source] = idx
            for item in category_items:
                value = item["value"]
                fields = [value["source"], value["target"]]
                if value.get("note"):
                    fields.append(value["note"])
                rendered = "\t".join(fields)
                idx = existing_by_source.get(value["source"])
                if idx is None:
                    existing_by_source[value["source"]] = len(existing_lines)
                    existing_lines.append(rendered)
                else:
                    existing_lines[idx] = rendered
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as stream:
                stream.write("\n".join(existing_lines).rstrip() + "\n")
            os.replace(tmp, path)
            paths.append(path)
        self._save_project_yaml(config)
        return paths

    def publish(self, artifact: str, submitted_items: list[dict[str, Any]]) -> dict[str, Any]:
        self._ensure_enabled()
        if artifact not in ARTIFACT_TYPES:
            raise AIAssistConfigurationError(f"unsupported AI Assist artifact: {artifact}")
        draft = self._read_draft(artifact)
        if draft is None:
            raise AIAssistConfigurationError(f"AI Assist {artifact} draft does not exist")
        corpus = load_project_corpus(self.project_dir, self.config_name)
        if draft.get("sourceHash") != corpus.source_hash:
            raise AIAssistConfigurationError(
                "project input changed after analysis; regenerate the draft before publishing"
            )
        saved_by_id = {
            str(item.get("id", "")): item
            for item in draft.get("items", [])
            if isinstance(item, dict)
        }
        accepted: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []
        for submitted in submitted_items:
            if not isinstance(submitted, dict):
                continue
            item_id = str(submitted.get("id", ""))
            saved = saved_by_id.get(item_id)
            if saved is None:
                skipped.append({"id": item_id, "reason": "unknown draft item"})
                continue
            value_raw = submitted.get("value", saved.get("value", {}))
            if not isinstance(value_raw, dict):
                skipped.append({"id": item_id, "reason": "artifact value must be an object"})
                continue
            value = _value_from_raw(artifact, value_raw)
            errors = _validate_value(artifact, value, corpus)
            if not saved.get("evidence"):
                errors.append("draft item has no verified evidence")
            if errors:
                skipped.append({"id": item_id, "reason": "; ".join(errors)})
                continue
            item = deepcopy(saved)
            item["value"] = value
            accepted.append(item)
        if not accepted:
            return {"success": True, "artifact": artifact, "published": [], "skipped": skipped, "files": []}
        if artifact == "address":
            files = [self._publish_address(accepted)]
        elif artifact == "pov":
            files = [self._publish_pov(accepted)]
        elif artifact == "route":
            files = [self._publish_route(accepted)]
        else:
            files = self._publish_dictionary(accepted)
        accepted_by_id = {item["id"]: item for item in accepted}
        for item in draft.get("items", []):
            if not isinstance(item, dict) or item.get("id") not in accepted_by_id:
                continue
            item["value"] = accepted_by_id[item["id"]]["value"]
            item["status"] = "published"
            item["publishedAt"] = _utcnow()
        write_json_atomic(self._draft_path(artifact), draft)
        return {
            "success": True,
            "artifact": artifact,
            "published": [item["id"] for item in accepted],
            "skipped": skipped,
            "files": files,
            "draft": draft,
        }


class ProjectAnalysisJob(AIAssistBackgroundJob):
    def __init__(
        self,
        project_dir: str,
        config_name: str,
        artifact: str,
        allow_restricted: bool,
    ) -> None:
        super().__init__("步驟")
        self.project_dir = project_dir
        self.config_name = config_name
        self.artifact = artifact
        self.allow_restricted = allow_restricted
        self.provider = ""
        self.model = ""
        self.items_found = 0

    def snapshot(self) -> dict[str, Any]:
        result = super().snapshot()
        with self.lock:
            result.update(
                {
                    "artifact": self.artifact,
                    "artifact_label": ARTIFACT_LABELS.get(self.artifact, self.artifact),
                    "provider": self.provider,
                    "model": self.model,
                    "items_found": self.items_found,
                }
            )
        return result


class ProjectAnalysisJobManager:
    def __init__(self) -> None:
        self._jobs: dict[str, ProjectAnalysisJob] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _key(project_dir: str) -> str:
        return os.path.normcase(os.path.abspath(project_dir))

    def status(self, project_dir: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(self._key(project_dir))
        return job.snapshot() if job is not None else {"status": "idle"}

    def stop(self, project_dir: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(self._key(project_dir))
        if job is None or job.status not in {"pending", "running"}:
            return {"status": "idle"}
        job.request_stop()
        return job.snapshot()

    def start(
        self,
        project_dir: str,
        project_config: dict[str, Any],
        config_name: str,
        artifact: str,
        *,
        allow_restricted: bool = False,
    ) -> dict[str, Any]:
        if artifact not in ARTIFACT_TYPES:
            raise AIAssistConfigurationError(f"unsupported AI Assist artifact: {artifact}")
        config = load_ai_assist_config(project_config)
        if not bool(config.get("enabled", False)):
            raise AIAssistConfigurationError(
                "AI Assist is disabled; enable aiAssist.enabled in the project config"
            )
        key = self._key(project_dir)
        with self._lock:
            existing = self._jobs.get(key)
            if existing is not None and existing.status in {"pending", "running"}:
                raise AIAssistConfigurationError(
                    "a project analysis job is already running for this project"
                )
            job = ProjectAnalysisJob(
                project_dir,
                config_name,
                artifact,
                allow_restricted,
            )
            job.provider = str(config["provider"])
            job.model = str(config["model"])
            job.add_log("info", f"準備產生 {ARTIFACT_LABELS[artifact]} 草稿")
            self._jobs[key] = job
        thread = threading.Thread(
            target=self._execute,
            args=(job, project_config),
            name="galtransl-ai-project-analysis",
            daemon=True,
        )
        thread.start()
        return job.snapshot()

    def _execute(
        self,
        job: ProjectAnalysisJob,
        project_config: dict[str, Any],
    ) -> None:
        try:
            asyncio.run(self._run(job, project_config))
        except ProjectAnalysisStopped as exc:
            job.mark_stopped(str(exc))
        except Exception as exc:
            job.mark_failed(exc)

    async def _run(
        self,
        job: ProjectAnalysisJob,
        project_config: dict[str, Any],
    ) -> None:
        job.mark_running(total_units=4, stage="載入專案語料")
        previous_stage = job.stage

        def on_progress(completed: int, total: int, stage: str, current: str) -> None:
            nonlocal previous_stage
            job.set_progress(
                completed,
                total_units=total,
                stage=stage,
                current_item=current,
            )
            if stage != previous_stage:
                job.add_log("info", stage + (f"：{current}" if current else ""))
                previous_stage = stage

        service = ProjectAnalysisService(
            job.project_dir,
            project_config,
            job.config_name,
        )
        draft = await service.generate(
            job.artifact,
            allow_restricted=job.allow_restricted,
            progress_callback=on_progress,
            stop_event=job.stop_event,
        )
        with job.lock:
            job.items_found = len(draft.get("items", []))
        job.mark_completed(
            f"{ARTIFACT_LABELS[job.artifact]}草稿已完成，共 {job.items_found} 項"
        )


PROJECT_ANALYSIS_JOBS = ProjectAnalysisJobManager()
