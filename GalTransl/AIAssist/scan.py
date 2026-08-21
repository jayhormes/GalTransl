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
from GalTransl.AIAssist.providers import create_provider


SCAN_DIR = os.path.join(".ai_assist", "scan")
RATINGS_FILE = "ratings.json"
TERMS_FILE = "terms.json"
PERSIST_EVERY = 25

# 内建 R18 词表：命中即整窗强制 R（不省模型调用——词汇收集仍需模型）。
# 可用 aiAssist.scan.ratingLexicon 追加、useDefaultLexicon: false 关闭。
DEFAULT_RATING_LEXICON = (
    "オマンコ|おまんこ|オマ〇コ|チンポ|ちんぽ|チンコ|ちんこ|おちんちん|オチンチン|チンチン|"
    "挿入|射精|精液|ザーメン|フェラ|オナニー|自慰|クリトリス|クリ|膣|亀頭|中出し|セックス|"
    "パイズリ|クンニ|勃起|愛液|乳首|乳輪|アナル|尻穴|レイプ|イラマ|"
    "ぬぷ|じゅぼ|じゅぽ|ぐちゅ|ずちゅ|にちゃ|ちゅぱ"
)

SCAN_SYSTEM_PROMPT = (
    "你是游戏文本扫描员。对给出的源文段落（多行）完成两件事，只输出一个 JSON：\n"
    '{"rating":"R"或"G","terms":["..."]}\n'
    "1. rating：整段是否包含 R18 性内容（性行为、性器官、体液、自慰、口交等描写，"
    "或对性事的直白讨论）。任何一行涉及即为 R，否则 G。\n"
    "2. terms：列出文本中出现的拟声词（如 ぬぷ、じゅぽ）、淫语俗语、特殊昵称或口癖词。"
    "只列文本中真实出现的字符串；没有则给空数组。\n"
    "除 JSON 外不要输出任何文字。"
)


def _utcnow_text() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _scan_output_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["rating", "terms"],
        "properties": {
            "rating": {"type": "string", "enum": ["R", "G"]},
            "terms": {"type": "array", "items": {"type": "string"}},
        },
    }


def load_scan_section(project_config: dict[str, Any]) -> dict[str, Any]:
    config = load_ai_assist_config(project_config)
    section = config.get("scan", {})
    if not isinstance(section, dict):
        section = {}
    return {
        "windowLines": max(1, min(50, int(section.get("windowLines", 9)))),
        "maxExamples": max(1, min(20, int(section.get("maxExamples", 5)))),
        "failClosed": bool(section.get("failClosed", True)),
        "useDefaultLexicon": bool(section.get("useDefaultLexicon", True)),
        "ratingLexicon": [
            str(item) for item in section.get("ratingLexicon", []) if str(item).strip()
        ]
        if isinstance(section.get("ratingLexicon", []), list)
        else [],
    }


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


def _stem(filename: str) -> str:
    return os.path.splitext(str(filename))[0]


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
                }
            )
    return windows


def filter_terms(terms: Any, window_text: str) -> list[str]:
    """幻觉防线：只保留真实出现在原文窗口中的词，去重、长度 >=2。"""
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
        seen.add(term)
        kept.append(term)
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


def load_scan_results(project_dir: str, project_config: dict[str, Any]) -> dict[str, Any]:
    scan_dir = _scan_dir(project_dir)
    ratings = _read_json(os.path.join(scan_dir, RATINGS_FILE)) or {}
    terms_data = _read_json(os.path.join(scan_dir, TERMS_FILE)) or {}
    dict_terms = load_dictionary_terms(project_dir, project_config)

    aggregated: dict[str, dict[str, Any]] = {}
    files_section = terms_data.get("files", {})
    if isinstance(files_section, dict):
        for filename, file_terms in files_section.items():
            if not isinstance(file_terms, dict):
                continue
            for term, info in file_terms.items():
                if not isinstance(info, dict):
                    continue
                bucket = aggregated.setdefault(
                    term, {"term": term, "count": 0, "files": [], "examples": []}
                )
                bucket["count"] += int(info.get("count", 0))
                bucket["files"].append(filename)
                for index in info.get("examples", []):
                    if len(bucket["examples"]) >= 8:
                        break
                    bucket["examples"].append({"filename": filename, "index": index})
    terms = sorted(aggregated.values(), key=lambda item: (-item["count"], item["term"]))
    for item in terms:
        item["in_dict"] = item["term"] in dict_terms or any(
            item["term"] in existing for existing in dict_terms
        )
    return {
        "ratings": ratings.get("files", {}),
        "ratingsMeta": {
            key: ratings.get(key)
            for key in ("updated_at", "provider", "model", "windowLines")
            if key in ratings
        },
        "terms": terms,
        "termsMeta": {
            key: terms_data.get(key)
            for key in ("updated_at", "provider", "model")
            if key in terms_data
        },
    }


class ScanJob:
    def __init__(self, project_dir: str, config_name: str, files: list[str] | None) -> None:
        self.project_dir = project_dir
        self.config_name = config_name
        self.files = files
        self.status = "pending"
        self.total_windows = 0
        self.done_windows = 0
        self.failed_windows = 0
        self.r_windows = 0
        self.current_file = ""
        self.terms_found = 0
        self.provider = ""
        self.model = ""
        self.error = ""
        self.started_at = _utcnow_text()
        self.finished_at = ""
        self.stop_event = threading.Event()
        self.lock = threading.Lock()

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            return {
                "status": self.status,
                "total_windows": self.total_windows,
                "done_windows": self.done_windows,
                "failed_windows": self.failed_windows,
                "r_windows": self.r_windows,
                "current_file": self.current_file,
                "terms_found": self.terms_found,
                "provider": self.provider,
                "model": self.model,
                "error": self.error,
                "started_at": self.started_at,
                "finished_at": self.finished_at,
            }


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
        job.stop_event.set()
        return job.snapshot()

    def start(
        self,
        project_dir: str,
        project_config: dict[str, Any],
        config_name: str,
        files: list[str] | None,
    ) -> dict[str, Any]:
        key = self._key(project_dir)
        with self._lock:
            existing = self._jobs.get(key)
            if existing is not None and existing.status in {"pending", "running"}:
                raise AIAssistConfigurationError("a text scan is already running for this project")
            job = ScanJob(project_dir, config_name, files)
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
            with job.lock:
                job.status = "failed"
                job.error = str(exc)
                job.finished_at = _utcnow_text()

    async def _run(self, job: ScanJob, project_config: dict[str, Any]) -> None:
        config = load_ai_assist_config(project_config)
        if not bool(config.get("enabled", False)):
            raise AIAssistConfigurationError(
                "AI Assist is disabled; enable aiAssist.enabled in the project config"
            )
        section = load_scan_section(project_config)
        lexicon = build_lexicon(section)
        corpus = load_project_corpus(job.project_dir, job.config_name)
        windows = build_windows(corpus.lines, section["windowLines"], job.files)
        if not windows:
            raise AIAssistConfigurationError("text scan matched no source lines")

        scan_dir = _scan_dir(job.project_dir)
        os.makedirs(scan_dir, exist_ok=True)
        ratings_path = os.path.join(scan_dir, RATINGS_FILE)
        terms_path = os.path.join(scan_dir, TERMS_FILE)
        ratings_data = _read_json(ratings_path) or {"version": 1, "files": {}}
        terms_data = _read_json(terms_path) or {"version": 1, "files": {}}
        ratings_files = ratings_data.setdefault("files", {})
        terms_files = terms_data.setdefault("files", {})
        # 重扫的文件整档重置（合并语义：未扫的文件保留旧结果）
        for filename in {window["filename"] for window in windows}:
            ratings_files[filename] = {}
            terms_files[filename] = {}

        with job.lock:
            job.status = "running"
            job.total_windows = len(windows)
            job.provider = str(config["provider"])
            job.model = str(config["model"])

        max_examples = section["maxExamples"]
        fail_closed = section["failClosed"]
        unique_terms: set[str] = set()

        def persist() -> None:
            stamp = _utcnow_text()
            for data in (ratings_data, terms_data):
                data["updated_at"] = stamp
                data["provider"] = str(config["provider"])
                data["model"] = str(config["model"])
            ratings_data["windowLines"] = section["windowLines"]
            write_json_atomic(ratings_path, ratings_data)
            write_json_atomic(terms_path, terms_data)

        async with create_provider(config, get_provider_options(config)) as provider:
            for position, window in enumerate(windows):
                if job.stop_event.is_set():
                    break
                window_text = "\n".join(window["texts"])
                lexicon_hit = bool(lexicon.search(window_text)) if lexicon else False
                rating = "R" if lexicon_hit else "G"
                terms: list[str] = []
                try:
                    result = await provider.generate_json(
                        system_prompt=SCAN_SYSTEM_PROMPT,
                        user_prompt="【文本】\n" + window_text,
                        output_schema=_scan_output_schema(),
                    )
                    if str(result.get("rating", "")).strip().upper().startswith("R"):
                        rating = "R"
                    terms = filter_terms(result.get("terms", []), window_text)
                except Exception:
                    with job.lock:
                        job.failed_windows += 1
                    if fail_closed and not lexicon_hit:
                        rating = "R"

                filename = window["filename"]
                file_ratings = ratings_files.setdefault(filename, {})
                for index in window["indices"]:
                    file_ratings[str(index)] = rating
                file_terms = terms_files.setdefault(filename, {})
                first_index = window["indices"][0] if window["indices"] else 0
                for term in terms:
                    info = file_terms.setdefault(term, {"count": 0, "examples": []})
                    info["count"] += 1
                    if len(info["examples"]) < max_examples:
                        info["examples"].append(first_index)
                    unique_terms.add(term)

                with job.lock:
                    job.done_windows = position + 1
                    job.current_file = filename
                    job.terms_found = len(unique_terms)
                    if rating == "R":
                        job.r_windows += 1
                if (position + 1) % PERSIST_EVERY == 0:
                    persist()

        persist()
        with job.lock:
            job.status = "stopped" if job.stop_event.is_set() else "completed"
            job.finished_at = _utcnow_text()


SCAN_JOBS = ScanJobManager()
