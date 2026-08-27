from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

import orjson


def _existing_json_style(path: str) -> tuple[bool, int, str, bool]:
    """Return compact, indent, newline, final-newline for an existing JSON file."""
    try:
        raw = Path(path).read_bytes()
    except OSError:
        return False, 2, "\n", True
    newline = "\r\n" if b"\r\n" in raw else "\n"
    final_newline = raw.endswith((b"\n", b"\r"))
    lines = raw.splitlines()
    compact = len(lines) <= 1
    indent = 2
    if not compact:
        for line in lines[1:]:
            if line.strip():
                indent = len(line) - len(line.lstrip(b" "))
                if indent <= 0:
                    indent = 2
                break
    return compact, indent, newline, final_newline


def write_json_atomic(path: str, value: Any) -> None:
    """Write JSON atomically without reformatting an existing project cache."""
    import json

    compact, indent, newline, final_newline = _existing_json_style(path)
    if compact:
        if os.path.isfile(path) and b": " in Path(path).read_bytes():
            text = json.dumps(value, ensure_ascii=False, separators=(", ", ": "))
        else:
            text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    else:
        text = json.dumps(value, ensure_ascii=False, indent=indent)
    if newline != "\n":
        text = text.replace("\n", newline)
    if final_newline and not text.endswith(newline):
        text += newline
    elif not final_newline:
        text = text.rstrip("\r\n")

    parent = os.path.dirname(path) or "."
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".ai-assist-", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp_path, path)
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)


def refresh_cache_entries(
    project_dir: str,
    config_name: str,
    entries: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Rebuild problem and final-preview fields after cache edits.

    This is the shared implementation used by both the normal cache editor and
    AI Assist. It deliberately treats ``pre_dst`` as the original translation
    and ``proofread_dst`` as the reviewed version.
    """

    from GalTransl.CSentense import CSentense
    from GalTransl.ConfigHelper import CProjectConfig, initDictList
    from GalTransl.Dictionary import CNormalDic, CGptDict
    from GalTransl.Frontend.LLMTranslate import (
        postprocess_trans_list,
        preprocess_trans_list,
    )
    from GalTransl.Problem import find_problems
    from GalTransl.TextPluginLoader import load_text_plugins

    proj_config = CProjectConfig(project_dir, config_name)
    dict_cfg = proj_config.getDictCfgSection()
    default_dic_dir = dict_cfg.get("defaultDictFolder", "")
    pre_dic = CNormalDic(
        initDictList(dict_cfg.get("preDict", []), default_dic_dir, project_dir)
    )
    post_dic = CNormalDic(
        initDictList(dict_cfg.get("postDict", []), default_dic_dir, project_dir)
    )
    gpt_dic = CGptDict(
        initDictList(dict_cfg.get("gpt.dict", []), default_dic_dir, project_dir)
    )
    if dict_cfg.get("sortDict", True):
        pre_dic.sort_dic()
        post_dic.sort_dic()
        gpt_dic.sort_dic()

    trans_list: list[CSentense] = []
    source_entries: list[dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        pre_src = str(entry.get("pre_src", "") or entry.get("pre_jp", ""))
        post_src = str(entry.get("post_src", "") or entry.get("post_jp", ""))
        if not post_src:
            continue
        speaker = entry.get("name", "")
        if isinstance(speaker, list):
            speaker = "/".join(str(value) for value in speaker)
        sentence = CSentense(pre_src, speaker, entry.get("index", 0))
        sentence.post_src = pre_src
        sentence.pre_dst = str(entry.get("pre_dst", "") or entry.get("pre_zh", ""))
        sentence.proofread_zh = str(
            entry.get("proofread_dst", "") or entry.get("proofread_zh", "")
        )
        sentence.post_dst = sentence.proofread_zh or sentence.pre_dst
        sentence.trans_by = str(entry.get("trans_by", ""))
        sentence.proofread_by = str(entry.get("proofread_by", ""))
        sentence.trans_conf = entry.get("trans_conf", 0)
        sentence.doub_content = str(entry.get("doub_content", ""))
        sentence.unknown_proper_noun = str(entry.get("unknown_proper_noun", ""))
        trans_list.append(sentence)
        source_entries.append(entry)

    for idx, sentence in enumerate(trans_list):
        if idx > 0:
            sentence.prev_tran = trans_list[idx - 1]
        if idx < len(trans_list) - 1:
            sentence.next_tran = trans_list[idx + 1]

    text_plugins = load_text_plugins(proj_config)
    preprocess_trans_list(trans_list, proj_config, pre_dic, text_plugins)
    postprocess_trans_list(trans_list, proj_config, post_dic, text_plugins)
    find_problems(trans_list, proj_config, gpt_dic)

    for entry, sentence in zip(source_entries, trans_list):
        if sentence.problem:
            entry["problem"] = sentence.problem
        else:
            entry.pop("problem", None)
        entry["post_dst_preview"] = sentence.post_dst
    return entries
