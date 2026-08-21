from __future__ import annotations

import asyncio
import os
import re
import threading
from datetime import datetime, timezone
from typing import Any

import orjson

from GalTransl import CACHE_FOLDERNAME
from GalTransl.AIAssist.cache_editor import write_json_atomic
from GalTransl.AIAssist.config import (
    AIAssistConfigurationError,
    get_provider_options,
    load_ai_assist_config,
)
from GalTransl.AIAssist.corpus import load_project_corpus
from GalTransl.AIAssist.job_status import AIAssistBackgroundJob
from GalTransl.AIAssist.providers import create_provider


SCAN_DIR = os.path.join(".ai_assist", "scan")
RATINGS_FILE = "ratings.json"
TERMS_FILE = "terms.json"
ENTITIES_FILE = "entities.json"
PERSIST_EVERY = 25

# 内建 R18 词表：命中即整窗强制 R（不省模型调用——词汇收集仍需模型）。
# 可用 aiAssist.scan.ratingLexicon 追加、useDefaultLexicon: false 关闭。
DEFAULT_RATING_LEXICON = (
    "オマンコ|おまんこ|オマ〇コ|チンポ|ちんぽ|チンコ|ちんこ|おちんちん|オチンチン|チンチン|"
    "挿入|射精|精液|ザーメン|フェラ|オナニー|自慰|クリトリス|クリ|膣|亀頭|中出し|セックス|"
    "パイズリ|クンニ|勃起|愛液|乳首|乳輪|アナル|尻穴|レイプ|イラマ|"
    "ぬぷ|じゅぼ|じゅぽ|ぐちゅ|ずちゅ|にちゃ|ちゅぱ"
)

# lab10/lab12 驗證定版：rating 49-50/50；terms 召回 10/16、幻觉 0。
# ⚠️ lab12 已否決「严格抽取契约」措辞用于本 prompt（召回掉到 7/16、幻觉 2）——
# 严格契约只用于 ENTITY_TERMS_PROMPT（该处 9/9）。改动此 prompt 前必须重跑量尺。
RATING_VOCAB_PROMPT = (
    "你是游戏文本扫描员。对给出的源文段落（多行）完成两件事，只输出一个 JSON：\n"
    '{"rating":"R"或"G","terms":["..."]}\n'
    "1. rating：整段是否包含 R18 性内容（性行为、性器官、体液、自慰、口交等描写，"
    "或对性事的直白讨论）。任何一行涉及即为 R，否则 G。\n"
    "2. terms：列出文本中出现的拟声词（如 ぬぷ、じゅぽ）、淫语俗语、特殊昵称或口癖词。"
    "只列文本中真实出现的字符串；没有则给空数组。\n"
    "除 JSON 外不要输出任何文字。"
)

ENTITY_TERMS_PROMPT = (
    "你是游戏文本实体词扫描员。从给出的源文段落（多行，括号内为说话者名）中抽取专有名词，"
    "只输出一个 JSON：\n"
    '{"terms":[{"term":"...","type":"..."}]}\n'
    "规则：\n"
    "1. type 只能是：person（人名）、location（地名/建筑）、organization（组织/家族/种族）、"
    "item（特殊物品/道具）。\n"
    "2. 只收这部作品特有的词；不收一般名词、普通物品、衣物、食品、交通工具与约定俗成的常见词。\n"
    "3. 词语边界取最短且完整的形式：人名不含称谓、敬称、头衔与职位（如さん、様、先生）。\n"
    "4. 只列文本中真实出现的字符串；同一个词只列一次；不确定就不要输出；没有则给空数组。\n"
    "除 JSON 外不要输出任何文字。"
)

ENTITY_TYPES = ("person", "location", "organization", "item")

# 结构片段防污染：候选含控制码/标记/转义片段一律拒收（它们真实存在于原文，
# 幻觉防线挡不住）。仅匹配明确的结构形态，不误伤自然文本的 「」／・等符号。
# 可用 aiAssist.scan.protectedPatterns 追加专案格式的 regex。
DEFAULT_PROTECTED_PATTERNS = (
    r"\*[0-9A-Fa-f]{2}",      # AI6WIN 类 *XX 控制码
    r"\\[rnt]",               # 字面转义 \n \r \t
    r"<[^<>]{1,24}>",         # HTML/ruby 类标签
    r"\{[^{}]{1,24}\}",       # 变数占位 {name}
    r"%[A-Za-z]",             # printf 类占位
    r"\[[0-9A-Za-z_]{1,16}\]",  # ASCII 标记 [tag]（不含日文括号内容）
    r"[＄$][A-Za-z0-9_]+",    # $var 类占位
)

# canonical key：只正规化英数字全形→半形（不做整词 NFKC，避免误伤半形假名/圈号/刻意字形）
_ALNUM_FW2HW = str.maketrans(
    "０１２３４５６７８９ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰＱＲＳＴＵＶＷＸＹＺ"
    "ａｂｃｄｅｆｇｈｉｊｋｌｍｎｏｐｑｒｓｔｕｖｗｘｙｚ",
    "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz",
)


def canonical_term(term: str) -> str:
    return str(term).translate(_ALNUM_FW2HW)


def _utcnow_text() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _stem(filename: str) -> str:
    return os.path.splitext(str(filename))[0]


def load_scan_section(project_config: dict[str, Any]) -> dict[str, Any]:
    config = load_ai_assist_config(project_config)
    section = config.get("scan", {})
    if not isinstance(section, dict):
        section = {}
    return {
        "windowLines": max(1, min(50, int(section.get("windowLines", 9)))),
        "entityWindowLines": max(1, min(80, int(section.get("entityWindowLines", 24)))),
        "maxExamples": max(1, min(20, int(section.get("maxExamples", 5)))),
        "failClosed": bool(section.get("failClosed", True)),
        "useDefaultLexicon": bool(section.get("useDefaultLexicon", True)),
        "ratingLexicon": [
            str(item) for item in section.get("ratingLexicon", []) if str(item).strip()
        ]
        if isinstance(section.get("ratingLexicon", []), list)
        else [],
        "protectedPatterns": [
            str(item) for item in section.get("protectedPatterns", []) if str(item).strip()
        ]
        if isinstance(section.get("protectedPatterns", []), list)
        else [],
    }


def build_protected(section: dict[str, Any]) -> re.Pattern[str]:
    patterns = list(DEFAULT_PROTECTED_PATTERNS) + section.get("protectedPatterns", [])
    try:
        return re.compile("|".join(f"(?:{p})" for p in patterns))
    except re.error as exc:
        raise AIAssistConfigurationError(
            f"invalid aiAssist.scan.protectedPatterns: {exc}"
        ) from exc


def build_lexicon(section: dict[str, Any]) -> re.Pattern[str] | None:
    patterns: list[str] = []
    if section.get("useDefaultLexicon", True):
        patterns.append(DEFAULT_RATING_LEXICON)
    patterns.extend(section.get("ratingLexicon", []))
    if not patterns:
        return None
    try:
        return re.compile("|".join(f"(?:{p})" for p in patterns))
    except re.error as exc:
        raise AIAssistConfigurationError(f"invalid aiAssist.scan.ratingLexicon: {exc}") from exc


def build_windows(
    corpus_lines: list[Any],
    window_lines: int,
    files: list[str] | None,
) -> list[dict[str, Any]]:
    # 档名比对含去扩展名（快取档 .json 与来源档扩展名可能不同）
    wanted = {str(f) for f in files} if files else None
    wanted_stems = {_stem(f) for f in wanted} if wanted else None
    per_file: dict[str, list[Any]] = {}
    for line in corpus_lines:
        if wanted is not None and line.filename not in wanted and _stem(line.filename) not in wanted_stems:
            continue
        per_file.setdefault(line.filename, []).append(line)
    windows: list[dict[str, Any]] = []
    for filename in sorted(per_file):
        lines = per_file[filename]
        for offset in range(0, len(lines), window_lines):
            chunk = lines[offset : offset + window_lines]
            windows.append(
                {
                    "filename": filename,
                    "indices": [line.index for line in chunk],
                    "texts": [line.text for line in chunk],
                    "speakers": [
                        "/".join(line.speaker) if isinstance(line.speaker, list) else (line.speaker or "")
                        for line in chunk
                    ],
                }
            )
    return windows


def filter_terms(
    terms: Any, window_text: str, protected: re.Pattern[str] | None = None
) -> list[str]:
    """幻觉防线：只保留真实出现在原文窗口中的词，去重、长度 >=2；
    含受保护结构片段（控制码/标记/转义）的候选一律拒收。"""
    if not isinstance(terms, list):
        return []
    kept: list[str] = []
    seen: set[str] = set()
    for raw in terms:
        term = str(raw).strip()
        if len(term) < 2 or term in seen:
            continue
        if term not in window_text:
            continue
        if protected is not None and protected.search(term):
            continue
        seen.add(term)
        kept.append(term)
    return kept


def filter_entity_terms(
    terms: Any, window_text: str, protected: re.Pattern[str] | None = None
) -> list[dict[str, str]]:
    """实体词版：{term, type} 结构、type 限定枚举、幻觉过滤、结构片段拒收、去重。"""
    if not isinstance(terms, list):
        return []
    kept: list[dict[str, str]] = []
    seen: set[str] = set()
    for raw in terms:
        if not isinstance(raw, dict):
            continue
        term = str(raw.get("term", "")).strip()
        etype = str(raw.get("type", "")).strip().lower()
        if len(term) < 2 or term in seen or etype not in ENTITY_TYPES:
            continue
        if term not in window_text:
            continue
        if protected is not None and protected.search(term):
            continue
        seen.add(term)
        kept.append({"term": term, "type": etype})
    return kept


def _scan_dir(project_dir: str) -> str:
    return os.path.join(project_dir, CACHE_FOLDERNAME, SCAN_DIR)


def _read_json(path: str) -> dict[str, Any] | None:
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "rb") as stream:
            value = orjson.loads(stream.read())
        return value if isinstance(value, dict) else None
    except Exception:
        return None


def load_dictionary_terms(project_dir: str, project_config: dict[str, Any]) -> set[str]:
    """收集专案已配置字典（译前/GPT/译后）的 src 词，用于标记候补是否已入典。"""
    dictionary = project_config.get("dictionary", {})
    if not isinstance(dictionary, dict):
        return set()
    default_dir = str(dictionary.get("defaultDictFolder", "Dict") or "Dict")
    entries: list[str] = []
    for key in ("preDict", "postDict"):
        value = dictionary.get(key, [])
        if isinstance(value, list):
            entries.extend(str(item) for item in value)
    gpt_section = dictionary.get("gpt.dict", [])
    if isinstance(gpt_section, list):
        entries.extend(str(item) for item in gpt_section)
    terms: set[str] = set()
    for entry in entries:
        entry = entry.strip()
        if not entry:
            continue
        if entry.startswith("(project_dir)"):
            path = os.path.join(project_dir, entry.replace("(project_dir)", ""))
        else:
            path = os.path.join(default_dir, entry)
        if not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8") as stream:
                for raw_line in stream:
                    line = raw_line.strip()
                    if not line or line.startswith("//"):
                        continue
                    src = line.split("\t")[0].strip()
                    if len(src) >= 2:
                        terms.add(src)
        except Exception:
            continue
    return terms


# ---------------------------------------------------------------------------
# 全文回查：逐行最长 span 优先（KEYWORDGACHA_RESEARCH P0）
# ---------------------------------------------------------------------------


def recount_terms(
    corpus_lines: list[Any],
    surfaces: set[str],
    max_examples: int,
) -> dict[str, dict[str, Any]]:
    """确定性全文回查。对每个 surface form 统计：

    - occurrence: 独立出现数（未被更长词的 span 覆盖）
    - contained: 被更长词覆盖、不重复计数的出现数
    - files / examples: 实际命中位置（filename/index/start/end）

    逐行处理：长词优先占用字符区间；子词与已占用区间重叠时记 contained，
    在其他行或非重叠位置独立出现时照常计数。
    """
    ordered = sorted((s for s in surfaces if s), key=len, reverse=True)
    stats: dict[str, dict[str, Any]] = {
        s: {"occurrence": 0, "contained": 0, "files": set(), "examples": []} for s in ordered
    }
    for line in corpus_lines:
        text = line.text
        candidates = [s for s in ordered if s in text]
        if not candidates:
            continue
        occupied: list[tuple[int, int]] = []
        for surface in candidates:  # 已按长度降序
            start = 0
            while True:
                pos = text.find(surface, start)
                if pos < 0:
                    break
                end = pos + len(surface)
                bucket = stats[surface]
                if any(pos < oe and end > os_ for os_, oe in occupied):
                    bucket["contained"] += 1
                else:
                    occupied.append((pos, end))
                    bucket["occurrence"] += 1
                    bucket["files"].add(line.filename)
                    if len(bucket["examples"]) < max_examples:
                        bucket["examples"].append(
                            {"filename": line.filename, "index": line.index, "start": pos, "end": end}
                        )
                start = end
    return stats


def _aggregate_candidates(
    files_section: Any,
    corpus_lines: list[Any] | None,
    dict_terms: set[str],
    max_examples: int,
    with_types: bool,
) -> list[dict[str, Any]]:
    """把 per-file 扫描数据聚合成候选清单：canonical 合并＋全文回查＋入典标记。"""
    window_support: dict[str, int] = {}
    fallback_files: dict[str, set[str]] = {}
    fallback_examples: dict[str, list[dict[str, Any]]] = {}
    type_votes: dict[str, dict[str, int]] = {}
    surfaces_by_canonical: dict[str, dict[str, int]] = {}

    if isinstance(files_section, dict):
        for filename, file_terms in files_section.items():
            if not isinstance(file_terms, dict):
                continue
            for surface, info in file_terms.items():
                if not isinstance(info, dict):
                    continue
                key = canonical_term(surface)
                count = int(info.get("count", 0))
                window_support[key] = window_support.get(key, 0) + count
                surfaces_by_canonical.setdefault(key, {})
                surfaces_by_canonical[key][surface] = (
                    surfaces_by_canonical[key].get(surface, 0) + count
                )
                fallback_files.setdefault(key, set()).add(filename)
                for index in info.get("examples", []):
                    bucket = fallback_examples.setdefault(key, [])
                    if len(bucket) < max_examples:
                        bucket.append({"filename": filename, "index": index})
                if with_types:
                    votes = type_votes.setdefault(key, {})
                    for etype, n in (info.get("types", {}) or {}).items():
                        votes[etype] = votes.get(etype, 0) + int(n)

    all_surfaces = {s for by_surface in surfaces_by_canonical.values() for s in by_surface}
    recounted = recount_terms(corpus_lines, all_surfaces, max_examples) if corpus_lines else None

    results: list[dict[str, Any]] = []
    for key, by_surface in surfaces_by_canonical.items():
        display = max(by_surface, key=by_surface.get)
        entry: dict[str, Any] = {
            "term": display,
            "canonical": key,
            "surface_forms": dict(sorted(by_surface.items(), key=lambda kv: -kv[1])),
            "window_support": window_support.get(key, 0),
        }
        if recounted is not None:
            occurrence = sum(recounted[s]["occurrence"] for s in by_surface)
            contained = sum(recounted[s]["contained"] for s in by_surface)
            if occurrence == 0:
                continue  # 纯残缺前缀（只以子串形式出现）：不进候选清单
            files: set[str] = set()
            examples: list[dict[str, Any]] = []
            for s in sorted(by_surface, key=lambda x: -by_surface[x]):
                files |= recounted[s]["files"]
                for ex in recounted[s]["examples"]:
                    if len(examples) < max_examples:
                        examples.append(ex)
            entry.update(
                count=occurrence,
                contained_count=contained,
                files=sorted(files),
                examples=examples,
            )
        else:
            entry.update(
                count=window_support.get(key, 0),
                contained_count=0,
                files=sorted(fallback_files.get(key, set())),
                examples=fallback_examples.get(key, []),
            )
        entry["in_dict"] = display in dict_terms or any(display in d for d in dict_terms)
        if with_types:
            votes = type_votes.get(key, {})
            entry["type"] = max(votes, key=votes.get) if votes else ""
            entry["type_votes"] = votes
        results.append(entry)
    results.sort(key=lambda item: (-item["count"], item["term"]))
    return results


def load_scan_results(
    project_dir: str,
    project_config: dict[str, Any],
    config_name: str = "config.yaml",
) -> dict[str, Any]:
    scan_dir = _scan_dir(project_dir)
    ratings = _read_json(os.path.join(scan_dir, RATINGS_FILE)) or {}
    terms_data = _read_json(os.path.join(scan_dir, TERMS_FILE)) or {}
    entities_data = _read_json(os.path.join(scan_dir, ENTITIES_FILE)) or {}
    dict_terms = load_dictionary_terms(project_dir, project_config)
    try:
        max_examples = load_scan_section(project_config)["maxExamples"]
    except AIAssistConfigurationError:
        max_examples = 5

    corpus_lines = None
    if terms_data.get("files") or entities_data.get("files"):
        try:
            corpus_lines = load_project_corpus(project_dir, config_name).lines
        except Exception:
            corpus_lines = None  # 回查失败时退回视窗支持数

    def meta(data: dict[str, Any]) -> dict[str, Any]:
        return {k: data.get(k) for k in ("updated_at", "provider", "model", "windowLines") if k in data}

    return {
        "ratings": ratings.get("files", {}),
        "ratingsMeta": meta(ratings),
        "terms": _aggregate_candidates(
            terms_data.get("files", {}), corpus_lines, dict_terms, max_examples, with_types=False
        ),
        "termsMeta": meta(terms_data),
        "entities": _aggregate_candidates(
            entities_data.get("files", {}), corpus_lines, dict_terms, max_examples, with_types=True
        ),
        "entitiesMeta": meta(entities_data),
        "recounted": corpus_lines is not None,
    }


# ---------------------------------------------------------------------------
# Analyzer 层：共用跑道（corpus/分窗/provider/进度/增量持久化），各自 prompt/schema/结果档
# ---------------------------------------------------------------------------


class ScanAnalyzer:
    """一种扫描模式。子类定义 prompt/schema/结果档与视窗结果的落账方式。"""

    name = ""
    result_files: tuple[str, ...] = ()

    def __init__(self, section: dict[str, Any]) -> None:
        self.section = section

    def window_lines(self) -> int:
        raise NotImplementedError

    def system_prompt(self) -> str:
        raise NotImplementedError

    def output_schema(self) -> dict[str, Any]:
        raise NotImplementedError

    def window_text(self, window: dict[str, Any]) -> str:
        return "\n".join(window["texts"])

    def load_results(self, scan_dir: str) -> dict[str, dict[str, Any]]:
        out = {}
        for fname in self.result_files:
            out[fname] = _read_json(os.path.join(scan_dir, fname)) or {"version": 1, "files": {}}
            out[fname].setdefault("files", {})
        return out

    def reset_file(self, results: dict[str, dict[str, Any]], filename: str) -> None:
        for data in results.values():
            data["files"][filename] = {}

    def apply_window(
        self,
        results: dict[str, dict[str, Any]],
        window: dict[str, Any],
        parsed: dict[str, Any] | None,
        job: "ScanJob",
    ) -> None:
        """parsed=None 代表 provider 呼叫失败（fail policy 由子类决定）。"""
        raise NotImplementedError

    def persist(self, scan_dir: str, results: dict[str, dict[str, Any]], config: dict[str, Any]) -> None:
        stamp = _utcnow_text()
        for fname, data in results.items():
            data["updated_at"] = stamp
            data["provider"] = str(config["provider"])
            data["model"] = str(config["model"])
            data["windowLines"] = self.window_lines()
            write_json_atomic(os.path.join(scan_dir, fname), data)


class RatingVocabAnalyzer(ScanAnalyzer):
    name = "rating_vocab"
    result_files = (RATINGS_FILE, TERMS_FILE)

    def __init__(self, section: dict[str, Any]) -> None:
        super().__init__(section)
        self.lexicon = build_lexicon(section)
        self.protected = build_protected(section)

    def window_lines(self) -> int:
        return int(self.section["windowLines"])

    def system_prompt(self) -> str:
        return RATING_VOCAB_PROMPT

    def output_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "additionalProperties": False,
            "required": ["rating", "terms"],
            "properties": {
                "rating": {"type": "string", "enum": ["R", "G"]},
                "terms": {"type": "array", "items": {"type": "string"}},
            },
        }

    def apply_window(self, results, window, parsed, job) -> None:
        window_text = self.window_text(window)
        lexicon_hit = bool(self.lexicon.search(window_text)) if self.lexicon else False
        rating = "R" if lexicon_hit else "G"
        terms: list[str] = []
        if parsed is not None:
            if str(parsed.get("rating", "")).strip().upper().startswith("R"):
                rating = "R"
            terms = filter_terms(parsed.get("terms", []), window_text, self.protected)
        elif self.section["failClosed"] and not lexicon_hit:
            rating = "R"  # fail-safe：判不了当 R，不外泄

        filename = window["filename"]
        file_ratings = results[RATINGS_FILE]["files"].setdefault(filename, {})
        for index in window["indices"]:
            file_ratings[str(index)] = rating
        if rating == "R":
            with job.lock:
                job.r_windows += 1
        file_terms = results[TERMS_FILE]["files"].setdefault(filename, {})
        first_index = window["indices"][0] if window["indices"] else 0
        for term in terms:
            info = file_terms.setdefault(term, {"count": 0, "examples": []})
            info["count"] += 1
            if len(info["examples"]) < self.section["maxExamples"]:
                info["examples"].append(first_index)
            job.note_term(term)


class EntityTermsAnalyzer(ScanAnalyzer):
    name = "entity_terms"
    result_files = (ENTITIES_FILE,)

    def __init__(self, section: dict[str, Any]) -> None:
        super().__init__(section)
        self.protected = build_protected(section)

    def window_lines(self) -> int:
        return int(self.section["entityWindowLines"])

    def system_prompt(self) -> str:
        return ENTITY_TERMS_PROMPT

    def output_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "additionalProperties": False,
            "required": ["terms"],
            "properties": {
                "terms": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["term", "type"],
                        "properties": {
                            "term": {"type": "string"},
                            "type": {"type": "string", "enum": list(ENTITY_TYPES)},
                        },
                    },
                }
            },
        }

    def window_text(self, window: dict[str, Any]) -> str:
        # 说话者作为 metadata 注入 prompt 文本（不改写 corpus）：（名）台词
        lines = []
        for speaker, text in zip(window["speakers"], window["texts"]):
            lines.append(f"（{speaker}）{text}" if speaker else text)
        return "\n".join(lines)

    def apply_window(self, results, window, parsed, job) -> None:
        if parsed is None:
            return  # 实体抽取失败没有 fail-safe 需求：跳过该窗
        window_text = self.window_text(window)
        entities = filter_entity_terms(parsed.get("terms", []), window_text, self.protected)
        filename = window["filename"]
        file_terms = results[ENTITIES_FILE]["files"].setdefault(filename, {})
        first_index = window["indices"][0] if window["indices"] else 0
        for item in entities:
            info = file_terms.setdefault(
                item["term"], {"count": 0, "examples": [], "types": {}}
            )
            info["count"] += 1
            info["types"][item["type"]] = info["types"].get(item["type"], 0) + 1
            if len(info["examples"]) < self.section["maxExamples"]:
                info["examples"].append(first_index)
            job.note_term(item["term"])


ANALYZERS: dict[str, type[ScanAnalyzer]] = {
    RatingVocabAnalyzer.name: RatingVocabAnalyzer,
    EntityTermsAnalyzer.name: EntityTermsAnalyzer,
}


# ---------------------------------------------------------------------------
# Job 管理
# ---------------------------------------------------------------------------


class ScanJob(AIAssistBackgroundJob):
    def __init__(self, project_dir: str, config_name: str, files: list[str] | None, mode: str) -> None:
        super().__init__("窗")
        self.project_dir = project_dir
        self.config_name = config_name
        self.files = files
        self.mode = mode
        self.total_windows = 0
        self.done_windows = 0
        self.failed_windows = 0
        self.r_windows = 0
        self.current_file = ""
        self.provider = ""
        self.model = ""
        self._terms: set[str] = set()

    def note_term(self, term: str) -> None:
        with self.lock:
            self._terms.add(canonical_term(term))

    def snapshot(self) -> dict[str, Any]:
        result = super().snapshot()
        with self.lock:
            result.update(
                {
                    "mode": self.mode,
                    "total_windows": self.total_windows,
                    "done_windows": self.done_windows,
                    "failed_windows": self.failed_windows,
                    "r_windows": self.r_windows,
                    "current_file": self.current_file,
                    "terms_found": len(self._terms),
                    "provider": self.provider,
                    "model": self.model,
                }
            )
        return result


class ScanJobManager:
    def __init__(self) -> None:
        self._jobs: dict[str, ScanJob] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _key(project_dir: str) -> str:
        return os.path.normcase(os.path.abspath(project_dir))

    def status(self, project_dir: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(self._key(project_dir))
        if job is None:
            return {"status": "idle"}
        return job.snapshot()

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
        files: list[str] | None,
        mode: str = "rating_vocab",
    ) -> dict[str, Any]:
        if mode not in ANALYZERS:
            raise AIAssistConfigurationError(
                f"unknown scan mode: {mode}; available: {', '.join(sorted(ANALYZERS))}"
            )
        key = self._key(project_dir)
        with self._lock:
            existing = self._jobs.get(key)
            if existing is not None and existing.status in {"pending", "running"}:
                raise AIAssistConfigurationError("a text scan is already running for this project")
            job = ScanJob(project_dir, config_name, files, mode)
            target = "全部來源檔" if not files else f"指定 {len(files)} 個來源檔"
            job.add_log("info", f"準備執行文本掃描：{target}")
            self._jobs[key] = job
        thread = threading.Thread(
            target=self._execute,
            args=(job, project_config),
            name="galtransl-ai-scan",
            daemon=True,
        )
        thread.start()
        return job.snapshot()

    def _execute(self, job: ScanJob, project_config: dict[str, Any]) -> None:
        try:
            asyncio.run(self._run(job, project_config))
        except Exception as exc:
            job.mark_failed(exc)

    async def _run(self, job: ScanJob, project_config: dict[str, Any]) -> None:
        job.mark_running(total_units=0, stage="載入專案語料")
        config = load_ai_assist_config(project_config)
        if not bool(config.get("enabled", False)):
            raise AIAssistConfigurationError(
                "AI Assist is disabled; enable aiAssist.enabled in the project config"
            )
        section = load_scan_section(project_config)
        analyzer = ANALYZERS[job.mode](section)
        corpus = load_project_corpus(job.project_dir, job.config_name)
        job.add_log("info", f"已載入 {len(corpus.files)} 個檔案、{len(corpus.lines)} 行原文")
        windows = build_windows(corpus.lines, analyzer.window_lines(), job.files)
        if not windows:
            raise AIAssistConfigurationError("text scan matched no source lines")

        scan_dir = _scan_dir(job.project_dir)
        os.makedirs(scan_dir, exist_ok=True)
        results = analyzer.load_results(scan_dir)

        with job.lock:
            job.total_windows = len(windows)
            job.provider = str(config["provider"])
            job.model = str(config["model"])
        job.set_progress(
            0,
            total_units=len(windows),
            stage="連線 AI provider",
            current_item=f"{job.provider} · {job.model}",
        )
        job.add_log("info", f"共建立 {len(windows)} 個掃描視窗")

        async with create_provider(config, get_provider_options(config)) as provider:
            job.add_log("info", f"AI provider 已連線：{job.provider} · {job.model}")
            previous_file = ""
            reset_files: set[str] = set()
            for position, window in enumerate(windows):
                if job.stop_event.is_set():
                    break
                filename = str(window["filename"])
                if filename != previous_file:
                    previous_file = filename
                    job.add_log("info", f"開始掃描 {filename}")
                job.set_progress(
                    position,
                    stage="分析文本視窗",
                    current_item=filename,
                )
                parsed: dict[str, Any] | None
                try:
                    request_task = asyncio.create_task(
                        provider.generate_json(
                            system_prompt=analyzer.system_prompt(),
                            user_prompt="【文本】\n" + analyzer.window_text(window),
                            output_schema=analyzer.output_schema(),
                        )
                    )
                    while not request_task.done():
                        if job.stop_event.is_set():
                            request_task.cancel()
                            await asyncio.gather(request_task, return_exceptions=True)
                            job.add_log("info", "目前的 AI 視窗請求已取消")
                            break
                        await asyncio.wait({request_task}, timeout=0.2)
                    if job.stop_event.is_set():
                        await asyncio.gather(request_task, return_exceptions=True)
                        break
                    parsed = await request_task
                except Exception as exc:
                    parsed = None
                    with job.lock:
                        job.failed_windows += 1
                    job.add_log("warning", f"{filename} 的第 {position + 1} 個視窗失敗：{exc}")
                # 只有第一個視窗真的完成（或依 failClosed 產生結果）後，才清掉該檔舊結果。
                # 因此在第一個 provider 請求期間中止，不會誤刪上一次掃描成果。
                if filename not in reset_files:
                    analyzer.reset_file(results, filename)
                    reset_files.add(filename)
                analyzer.apply_window(results, window, parsed, job)
                with job.lock:
                    job.done_windows = position + 1
                    job.current_file = filename
                job.set_progress(
                    position + 1,
                    stage="分析文本視窗",
                    current_item=filename,
                )
                if (position + 1) % PERSIST_EVERY == 0:
                    analyzer.persist(scan_dir, results, config)
                    job.add_log("info", f"已增量保存 {position + 1} / {len(windows)} 個視窗")

        job.set_progress(job.done_windows, stage="保存掃描結果", current_item="")
        analyzer.persist(scan_dir, results, config)
        if job.stop_event.is_set():
            job.mark_stopped("文本掃描已停止；已完成的結果已保存")
        else:
            job.mark_completed(
                f"文本掃描完成：{job.done_windows} 個視窗，發現 {len(job._terms)} 個候選詞"
            )


SCAN_JOBS = ScanJobManager()


# ---------------------------------------------------------------------------
# AI 入典：把選取的掃描候補交給 provider 擬定譯法/備註，直接寫入專案字典。
# 人工後續在字典管理頁維護成品，而不是對剪貼簿清單逐個手填。
# ---------------------------------------------------------------------------

ENRICH_BATCH = 8
ENRICH_PROMPT = (
    "你是游戏翻译术语表编辑。根据例句为每个候选词拟定固定译法与备注，只输出一个 JSON：\n"
    '{"items":[{"term":"...","target":"...","note":"..."}]}\n'
    "规则：\n"
    "1. target：该词在目标语言下的固定译法；拟声词给惯用拟声写法或音译。\n"
    "2. note：极简说明词性或用法（如 拟声词、昵称、俗语、地名），不要包含任何人称代词。\n"
    "3. 每个候选词恰好回传一次，term 原样抄回；无法判断时 target 给空字符串。\n"
    "除 JSON 外不要输出任何文字。"
)


def _coerce_enrich_items(result: Any) -> list[Any]:
    if not isinstance(result, dict):
        return []
    items = result.get("items")
    if isinstance(items, list) and items:
        return items
    if "term" in result:
        return [result]
    coerced: list[Any] = []
    for value in result.values():
        candidates = value if isinstance(value, list) else [value]
        for candidate in candidates:
            if isinstance(candidate, dict) and "term" in candidate:
                coerced.append(candidate)
    return coerced


class TermEnrichJob(AIAssistBackgroundJob):
    def __init__(self, project_dir: str, config_name: str, terms: list[dict[str, Any]]) -> None:
        super().__init__("詞")
        self.project_dir = project_dir
        self.config_name = config_name
        self.terms = terms
        self.provider = ""
        self.model = ""
        self.added: list[dict[str, str]] = []
        self.skipped: list[str] = []

    def snapshot(self) -> dict[str, Any]:
        result = super().snapshot()
        with self.lock:
            result.update(
                {
                    "provider": self.provider,
                    "model": self.model,
                    "added_terms": list(self.added),
                    "skipped_terms": list(self.skipped),
                }
            )
        return result


class TermEnrichManager:
    def __init__(self) -> None:
        self._jobs: dict[str, TermEnrichJob] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _key(project_dir: str) -> str:
        return os.path.normcase(os.path.abspath(project_dir))

    def status(self, project_dir: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(self._key(project_dir))
        if job is None:
            return {"status": "idle"}
        return job.snapshot()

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
        terms: list[dict[str, Any]],
    ) -> dict[str, Any]:
        cleaned: list[dict[str, Any]] = []
        seen: set[str] = set()
        for raw in terms:
            if not isinstance(raw, dict):
                continue
            term = str(raw.get("term", "")).strip()
            if len(term) < 2 or term in seen:
                continue
            seen.add(term)
            cleaned.append({"term": term, "type": str(raw.get("type", "")).strip()})
        if not cleaned:
            raise AIAssistConfigurationError("no valid terms to enrich")
        key = self._key(project_dir)
        with self._lock:
            existing = self._jobs.get(key)
            if existing is not None and existing.status in {"pending", "running"}:
                raise AIAssistConfigurationError("a term enrichment is already running for this project")
            job = TermEnrichJob(project_dir, config_name, cleaned)
            job.add_log("info", f"準備 AI 入典：{len(cleaned)} 個候選詞")
            self._jobs[key] = job
        thread = threading.Thread(
            target=self._execute,
            args=(job, project_config),
            name="galtransl-ai-enrich",
            daemon=True,
        )
        thread.start()
        return job.snapshot()

    def _execute(self, job: TermEnrichJob, project_config: dict[str, Any]) -> None:
        try:
            asyncio.run(self._run(job, project_config))
        except Exception as exc:
            job.mark_failed(exc)

    async def _run(self, job: TermEnrichJob, project_config: dict[str, Any]) -> None:
        job.mark_running(total_units=len(job.terms), stage="載入專案語料")
        config = load_ai_assist_config(project_config)
        if not bool(config.get("enabled", False)):
            raise AIAssistConfigurationError(
                "AI Assist is disabled; enable aiAssist.enabled in the project config"
            )
        with job.lock:
            job.provider = str(config["provider"])
            job.model = str(config["model"])
        corpus = load_project_corpus(job.project_dir, job.config_name)
        common = project_config.get("common", {})
        target_language = str(common.get("language", "zh-cn")) if isinstance(common, dict) else "zh-cn"

        # 一次線性掃描收集每詞至多 3 條例句
        contexts: dict[str, list[str]] = {item["term"]: [] for item in job.terms}
        pending = set(contexts)
        for line in corpus.lines:
            if not pending:
                break
            for term in list(pending):
                if term in line.text:
                    contexts[term].append(line.text[:120])
                    if len(contexts[term]) >= 3:
                        pending.discard(term)
        job.add_log("info", f"已為 {sum(1 for v in contexts.values() if v)} 個詞收集例句")

        entries: list[dict[str, Any]] = []
        batches = [job.terms[i : i + ENRICH_BATCH] for i in range(0, len(job.terms), ENRICH_BATCH)]
        async with create_provider(config, get_provider_options(config)) as provider:
            job.add_log("info", f"AI provider 已連線：{job.provider} · {job.model}")
            done = 0
            for batch_index, batch in enumerate(batches):
                if job.stop_event.is_set():
                    break
                job.set_progress(
                    done,
                    stage=f"擬定譯法（批次 {batch_index + 1}/{len(batches)}）",
                    current_item="、".join(item["term"] for item in batch)[:40],
                )
                blocks = []
                for item in batch:
                    lines = "\n".join(f"  例句：{text}" for text in contexts.get(item["term"], []))
                    type_note = f"（類型：{item['type']}）" if item.get("type") else ""
                    blocks.append(f"候選詞：{item['term']}{type_note}\n{lines}")
                user_prompt = f"目标语言：{target_language}\n\n" + "\n\n".join(blocks)
                request_task = asyncio.ensure_future(
                    provider.generate_json(
                        system_prompt=ENRICH_PROMPT,
                        user_prompt=user_prompt,
                        output_schema={
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["items"],
                            "properties": {"items": {"type": "array", "items": {
                                "type": "object",
                                "additionalProperties": False,
                                "required": ["term", "target", "note"],
                                "properties": {
                                    "term": {"type": "string"},
                                    "target": {"type": "string"},
                                    "note": {"type": "string"},
                                },
                            }}},
                        },
                    )
                )
                parsed: dict[str, Any] | None
                try:
                    while not request_task.done():
                        if job.stop_event.is_set():
                            request_task.cancel()
                            await asyncio.gather(request_task, return_exceptions=True)
                            break
                        await asyncio.wait({request_task}, timeout=0.2)
                    if job.stop_event.is_set():
                        break
                    parsed = await request_task
                except Exception as exc:
                    parsed = None
                    job.add_log("warning", f"批次 {batch_index + 1} 失敗：{exc}")
                requested = {item["term"] for item in batch}
                if parsed is not None:
                    for raw in _coerce_enrich_items(parsed):
                        if not isinstance(raw, dict):
                            continue
                        term = str(raw.get("term", "")).strip()
                        target = str(raw.get("target", "")).strip()
                        note = str(raw.get("note", "")).strip()
                        if term not in requested:
                            continue
                        requested.discard(term)
                        if not target:
                            with job.lock:
                                job.skipped.append(term)
                            continue
                        entries.append(
                            {"value": {"source": term, "target": target, "category": "gpt", "note": note}}
                        )
                        with job.lock:
                            job.added.append({"term": term, "target": target, "note": note})
                for missing in sorted(requested):
                    with job.lock:
                        job.skipped.append(missing)
                done += len(batch)
                job.set_progress(done, stage=f"擬定譯法（批次 {batch_index + 1}/{len(batches)}）")

        if entries:
            from GalTransl.AIAssist.project_analysis import ProjectAnalysisService

            publisher = ProjectAnalysisService(job.project_dir, project_config, job.config_name)
            paths = publisher._publish_dictionary(entries)
            job.add_log("success", f"已寫入字典：{'、'.join(os.path.basename(p) for p in paths)}")
        if job.stop_event.is_set():
            job.mark_stopped(f"AI 入典已停止；已寫入 {len(entries)} 詞")
        else:
            job.mark_completed(f"AI 入典完成：寫入 {len(entries)} 詞、跳過 {len(job.skipped)} 詞")


ENRICH_JOBS = TermEnrichManager()


# ---------------------------------------------------------------------------
# 兩階段第二段：AI 補充字典——對既有詞條用（通常較強的）當前後端精修欄位。
# 典型流程：9B 便宜入典 → 切換 profile 到雲端 → 補充備註（可選同時修譯文）。
# ---------------------------------------------------------------------------


def _dict_refine_prompt(fields: set[str]) -> str:
    if "target" in fields:
        shape = '{"items":[{"term":"...","target":"...","note":"..."}]}'
        extra = "2. target：给出更准确的固定译法；现有译法已正确时原样抄回。\n"
    else:
        shape = '{"items":[{"term":"...","note":"..."}]}'
        extra = ""
    return (
        "你是游戏翻译术语表编辑。根据例句为既有词条改写指定栏位，只输出一个 JSON：\n"
        f"{shape}\n"
        "规则：\n"
        "1. 备注是给翻译模型看的使用提示：词性、语域、使用场合或固定搭配，尽量精简；"
        "不要重复译文内容，不要包含任何人称代词。\n"
        f"{extra}"
        "3. 每个词条恰好回传一次，term 原样抄回。\n"
        "除 JSON 外不要输出任何文字。"
    )


class DictRefineJob(AIAssistBackgroundJob):
    def __init__(self, project_dir: str, config_name: str, dict_file: str,
                 sources: list[str] | None, fields: set[str]) -> None:
        super().__init__("詞")
        self.project_dir = project_dir
        self.config_name = config_name
        self.dict_file = dict_file
        self.sources = sources
        self.fields = fields
        self.provider = ""
        self.model = ""
        self.updated: list[dict[str, str]] = []

    def snapshot(self) -> dict[str, Any]:
        result = super().snapshot()
        with self.lock:
            result.update(
                {
                    "provider": self.provider,
                    "model": self.model,
                    "dict_file": self.dict_file,
                    "fields": sorted(self.fields),
                    "updated_terms": list(self.updated),
                }
            )
        return result


class DictRefineManager:
    def __init__(self) -> None:
        self._jobs: dict[str, NoteRefineJob] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _key(project_dir: str) -> str:
        return os.path.normcase(os.path.abspath(project_dir))

    def status(self, project_dir: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(self._key(project_dir))
        if job is None:
            return {"status": "idle"}
        return job.snapshot()

    def stop(self, project_dir: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(self._key(project_dir))
        if job is None or job.status not in {"pending", "running"}:
            return {"status": "idle"}
        job.request_stop()
        return job.snapshot()

    @staticmethod
    def _resolve_dict_file(project_dir: str, project_config: dict[str, Any], dict_file: str) -> str:
        """dict_file 必須是專案 config 已掛載的 (project_dir) 字典檔，防任意路徑寫入。"""
        wanted = str(dict_file).replace("(project_dir)", "").lstrip("/\\").strip()
        if not wanted or os.path.basename(wanted) != wanted:
            raise AIAssistConfigurationError(f"invalid dictionary file: {dict_file!r}")
        dictionary = project_config.get("dictionary", {})
        configured: list[str] = []
        if isinstance(dictionary, dict):
            for key in ("gpt.dict", "preDict", "postDict"):
                values = dictionary.get(key, [])
                if isinstance(values, list):
                    configured.extend(str(v) for v in values)
        for entry in configured:
            if entry.startswith("(project_dir)") and entry.replace("(project_dir)", "").lstrip("/\\") == wanted:
                path = os.path.join(project_dir, wanted)
                if os.path.isfile(path):
                    return path
                raise AIAssistConfigurationError(f"dictionary file not found: {wanted}")
        raise AIAssistConfigurationError(f"dictionary file is not configured in this project: {wanted}")

    def start(
        self,
        project_dir: str,
        project_config: dict[str, Any],
        config_name: str,
        dict_file: str,
        sources: list[str] | None = None,
        fields: list[str] | None = None,
    ) -> dict[str, Any]:
        self._resolve_dict_file(project_dir, project_config, dict_file)  # 先驗證
        cleaned_sources = None
        if sources:
            cleaned_sources = [str(s).strip() for s in sources if str(s).strip()]
        field_set = {str(f).strip() for f in (fields or ["note"]) if str(f).strip() in ("note", "target")}
        if not field_set:
            raise AIAssistConfigurationError("fields must include note and/or target")
        key = self._key(project_dir)
        with self._lock:
            existing = self._jobs.get(key)
            if existing is not None and existing.status in {"pending", "running"}:
                raise AIAssistConfigurationError("a dictionary refinement is already running for this project")
            job = DictRefineJob(project_dir, config_name, dict_file, cleaned_sources, field_set)
            job.add_log("info", f"準備 AI 補充（{'＋'.join(sorted(field_set))}）：{dict_file}")
            self._jobs[key] = job
        thread = threading.Thread(
            target=self._execute, args=(job, project_config),
            name="galtransl-ai-noterefine", daemon=True,
        )
        thread.start()
        return job.snapshot()

    def _execute(self, job: DictRefineJob, project_config: dict[str, Any]) -> None:
        try:
            asyncio.run(self._run(job, project_config))
        except Exception as exc:
            job.mark_failed(exc)

    async def _run(self, job: DictRefineJob, project_config: dict[str, Any]) -> None:
        job.mark_running(total_units=0, stage="讀取字典")
        config = load_ai_assist_config(project_config)
        if not bool(config.get("enabled", False)):
            raise AIAssistConfigurationError(
                "AI Assist is disabled; enable aiAssist.enabled in the project config"
            )
        with job.lock:
            job.provider = str(config["provider"])
            job.model = str(config["model"])
        path = self._resolve_dict_file(job.project_dir, project_config, job.dict_file)
        raw_lines = open(path, encoding="utf-8").read().splitlines()
        entries: list[tuple[int, str, str, str]] = []  # (line_idx, src, dst, note)
        wanted = set(job.sources) if job.sources else None
        for idx, line in enumerate(raw_lines):
            if not line.strip() or line.lstrip().startswith(("#", "//", "\\\\")):
                continue
            parts = line.split("\t")
            src = parts[0].strip() if parts else ""
            if len(src) < 2 or (wanted is not None and src not in wanted):
                continue
            entries.append((idx, src, parts[1].strip() if len(parts) > 1 else "",
                            parts[2].strip() if len(parts) > 2 else ""))
        if not entries:
            raise AIAssistConfigurationError("no matching dictionary entries to refine")
        job.set_progress(0, total_units=len(entries), stage="載入專案語料")
        corpus = load_project_corpus(job.project_dir, job.config_name)
        contexts: dict[str, list[str]] = {src: [] for _, src, _, _ in entries}
        pending = set(contexts)
        for line in corpus.lines:
            if not pending:
                break
            for term in list(pending):
                if term in line.text:
                    contexts[term].append(line.text[:120])
                    if len(contexts[term]) >= 3:
                        pending.discard(term)

        common = project_config.get("common", {})
        target_language = str(common.get("language", "zh-cn")) if isinstance(common, dict) else "zh-cn"
        updates_by_src: dict[str, dict[str, str]] = {}
        batches = [entries[i : i + ENRICH_BATCH] for i in range(0, len(entries), ENRICH_BATCH)]
        async with create_provider(config, get_provider_options(config)) as provider:
            job.add_log("info", f"AI provider 已連線：{job.provider} · {job.model}")
            done = 0
            for batch_index, batch in enumerate(batches):
                if job.stop_event.is_set():
                    break
                job.set_progress(
                    done,
                    stage=f"精修備註（批次 {batch_index + 1}/{len(batches)}）",
                    current_item="、".join(src for _, src, _, _ in batch)[:40],
                )
                blocks = []
                for _, src, dst, note in batch:
                    lines = "\n".join(f"  例句：{text}" for text in contexts.get(src, []))
                    blocks.append(f"詞條：{src}\t{dst}\n  現有備註：{note or '（無）'}\n{lines}")
                user_prompt = f"目标语言：{target_language}\n\n" + "\n\n".join(blocks)
                parsed: dict[str, Any] | None
                item_props: dict[str, Any] = {
                    "term": {"type": "string"},
                    "note": {"type": "string"},
                }
                required = ["term", "note"]
                if "target" in job.fields:
                    item_props["target"] = {"type": "string"}
                    required = ["term", "target", "note"]
                request_task = asyncio.ensure_future(
                    provider.generate_json(
                        system_prompt=_dict_refine_prompt(job.fields),
                        user_prompt=user_prompt,
                        output_schema={
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["items"],
                            "properties": {"items": {"type": "array", "items": {
                                "type": "object",
                                "additionalProperties": False,
                                "required": required,
                                "properties": item_props,
                            }}},
                        },
                    )
                )
                try:
                    while not request_task.done():
                        if job.stop_event.is_set():
                            request_task.cancel()
                            await asyncio.gather(request_task, return_exceptions=True)
                            break
                        await asyncio.wait({request_task}, timeout=0.2)
                    if job.stop_event.is_set():
                        break
                    parsed = await request_task
                except Exception as exc:
                    parsed = None
                    job.add_log("warning", f"批次 {batch_index + 1} 失敗：{exc}")
                if parsed is not None:
                    requested = {src for _, src, _, _ in batch}
                    for raw in _coerce_enrich_items(parsed):
                        if not isinstance(raw, dict):
                            continue
                        term = str(raw.get("term", "")).strip()
                        if term not in requested:
                            continue
                        update: dict[str, str] = {}
                        note = str(raw.get("note", "")).strip()
                        if "note" in job.fields and note:
                            update["note"] = note
                        if "target" in job.fields:
                            target = str(raw.get("target", "")).strip()
                            if target:
                                update["target"] = target
                        if update:
                            updates_by_src[term] = update
                done += len(batch)
                job.set_progress(done)

        # 寫回指定欄位（保留註解與空行；同 src 多行都更新）
        changed = 0
        for idx, src, dst, old_note in entries:
            update = updates_by_src.get(src)
            if update is None:
                continue
            new_dst = update.get("target", dst)
            new_note = update.get("note", old_note)
            if new_dst == dst and new_note == old_note:
                continue
            fields_out = [src, new_dst]
            if new_note:
                fields_out.append(new_note)
            raw_lines[idx] = "\t".join(fields_out)
            changed += 1
            with job.lock:
                job.updated.append({"term": src, "target": new_dst, "note": new_note})
        if changed:
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as stream:
                stream.write("\n".join(raw_lines).rstrip() + "\n")
            os.replace(tmp, path)
            job.add_log("success", f"已更新 {changed} 條 → {os.path.basename(path)}")
        if job.stop_event.is_set():
            job.mark_stopped(f"AI 補充已停止；已更新 {changed} 條")
        else:
            job.mark_completed(f"AI 補充完成：更新 {changed} 條")


DICT_REFINE_JOBS = DictRefineManager()
