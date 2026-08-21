from __future__ import annotations

import os
from typing import Any

import orjson


def write_json_atomic(path: str, value: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp_path = path + ".tmp"
    with open(tmp_path, "wb") as stream:
        stream.write(orjson.dumps(value, option=orjson.OPT_INDENT_2))
    os.replace(tmp_path, path)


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

    # The cache editor historically does not initialize runtime text plugins;
    # preserve that behavior while centralizing dictionary/problem rebuilding.
    preprocess_trans_list(trans_list, proj_config, pre_dic, None)
    postprocess_trans_list(trans_list, proj_config, post_dic, None)
    find_problems(trans_list, proj_config, gpt_dic)

    for entry, sentence in zip(source_entries, trans_list):
        if sentence.problem:
            entry["problem"] = sentence.problem
        else:
            entry.pop("problem", None)
        entry["post_dst_preview"] = sentence.post_dst
    return entries
