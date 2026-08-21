"""
分析问题
"""

import re
import unicodedata

from GalTransl.CSentense import CTransList
from GalTransl.ConfigHelper import CProjectConfig, CProblemType
from GalTransl.Utils import (
    get_most_common_char,
    contains_japanese,
    contains_english,
    punctuation_zh,
    contains_korean,
    is_all_gbk,
    extract_control_substrings
)
from GalTransl.Dictionary import CGptDict

MONOLOGUE_MALE_HE_EXCLUDES = (
    "其他",
    "他们",
    "他人",
    "他乡",
    "他国",
    "他日",
    "他山",
)

_FULLWIDTH_ALNUM_RE = re.compile(r"[０-９Ａ-Ｚａ-ｚ]+")
_HALFWIDTH_ALNUM_RE = re.compile(r"[0-9A-Za-z]+")
_FULLWIDTH_ALNUM_TABLE = str.maketrans(
    "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz",
    "０１２３４５６７８９ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰＱＲＳＴＵＶＷＸＹＺａｂｃｄｅｆｇｈｉｊｋｌｍｎｏｐｑｒｓｔｕｖｗｘｙｚ",
)


def _semantic_char_count(text: str) -> int:
    return sum(1 for char in text if unicodedata.category(char)[:1] in {"L", "N"})


def _translation_collapse_reasons(source: str, translation: str) -> list[str]:
    source = str(source or "")
    translation = str(translation or "")
    if not translation.strip():
        return ["空譯文"]

    source_chars = _semantic_char_count(source)
    target_chars = _semantic_char_count(translation)
    reasons: list[str] = []
    if source_chars > 0 and target_chars == 0:
        reasons.append("僅剩符號")
    elif source_chars >= 8 and target_chars <= 1:
        reasons.append(f"內容過短({target_chars}/{source_chars})")
    elif source_chars >= 16 and target_chars / max(source_chars, 1) < 0.1:
        reasons.append(f"內容過短({target_chars}/{source_chars})")

    normalized_source = unicodedata.normalize("NFKC", source).strip()
    normalized_target = unicodedata.normalize("NFKC", translation).strip()
    if source_chars >= 2 and normalized_source == normalized_target:
        reasons.append("原文未翻譯")
    return reasons


def _width_mismatch_details(source: str, translation: str) -> list[str]:
    """Find alphanumeric tokens preserved with a different character width."""

    details: list[str] = []
    seen: set[tuple[str, str]] = set()
    for token in _FULLWIDTH_ALNUM_RE.findall(str(source or "")):
        converted = unicodedata.normalize("NFKC", token)
        pair = (token, converted)
        if pair not in seen and token not in translation and converted in translation:
            details.append(f"{token}→{converted}")
            seen.add(pair)
    for token in _HALFWIDTH_ALNUM_RE.findall(str(source or "")):
        converted = token.translate(_FULLWIDTH_ALNUM_TABLE)
        pair = (token, converted)
        if pair not in seen and token not in translation and converted in translation:
            details.append(f"{token}→{converted}")
            seen.add(pair)
    return details

def find_problems(
    trans_list: CTransList,
    projectConfig: CProjectConfig,
    gpt_dict: CGptDict = None,
) -> None:
    """
    此函数接受一个翻译列表，查找其中的问题并将其记录在每个翻译对象的 `problem` 属性中。

    参数:
    - trans_list: 翻译对象列表。
    - find_type: 要查找的问题类型列表。
    - arinashi_dict: 一个自定义字典，其中的键值对将会被用于查找问题。

    返回值:
    - 无返回值，但会修改每个翻译对象的 `problem` 属性。
    """
    arinashi_dict = projectConfig.getProblemAnalyzeArinashiDict()
    find_type = projectConfig.getProblemAnalyzeConfig("problemList")
    if not find_type:
        find_type = projectConfig.getProblemAnalyzeConfig("GPT35")  # 兼容旧版

    for tran in trans_list:
        pre_src = tran.pre_src
        post_src = tran.post_src
        pre_dst = tran.pre_dst
        post_dst = tran.post_dst
        if pre_dst == "" and CProblemType.译文崩坏 not in find_type:
            continue
        # 人工背書行（TM-approved／已校對）不再標示問題：核可即核可
        if getattr(tran, "proofread_by", "") and "TM-approved" in tran.proofread_by:
            tran.problem = ""
            continue
        n_symbol = ""
        if "\\r\\n" in pre_src:
            n_symbol = "\\r\\n"
        elif "\r\n" in pre_src:
            n_symbol = "\r\n"
        elif "\\n" in pre_src:
            n_symbol = "\\n"
        elif "\n" in pre_src:
            n_symbol = "\n"
        if projectConfig.getlbSymbol() != "auto" and projectConfig.getlbSymbol() != "":
            n_symbol = projectConfig.getlbSymbol()

        problem_list = []
        if CProblemType.译文崩坏 in find_type:
            collapse_reasons = _translation_collapse_reasons(pre_src, post_dst)
            if collapse_reasons:
                problem_list.append(f"译文崩坏：{'、'.join(collapse_reasons)}")
        if CProblemType.全半角不一致 in find_type:
            width_details = _width_mismatch_details(pre_src, post_dst)
            if width_details:
                problem_list.append(f"全半角不一致：{'、'.join(width_details)}")
        if CProblemType.词频过高 in find_type:
            most_word, word_count = get_most_common_char(pre_dst)
            most_word_src, word_count_src = get_most_common_char(pre_src)
            if word_count > 20 and word_count > word_count_src * 2:
                problem_list.append(f"词频过高：'{most_word}'{str(word_count)}次")
        if CProblemType.标点错漏 in find_type:
            char_to_error = {
                ("（", ")"): "括号",
                "：": "冒号",
                "*": "*符号",
                "；": "；符号",
                "[": "[符号",
                "<": "<符号",
                ("『", "「", "“"): "引号",
            }

            for chars, error in char_to_error.items():
                if isinstance(chars, tuple):
                    if not any(char in pre_src for char in chars):
                        if any(char in post_dst for char in chars):
                            problem_list.append(f"本无{error}")
                    elif any(char in pre_src for char in chars):
                        if not any(char in post_dst for char in chars):
                            problem_list.append(f"本有{error}")
                else:
                    if chars not in pre_src:
                        if chars in post_dst:
                            problem_list.append(f"本无{error}")
                    elif chars in pre_src:
                        if chars not in post_dst:
                            problem_list.append(f"本有{error}")

            if contains_korean(pre_dst) and not contains_korean(pre_src):
                problem_list.append("本无韩文")
        if CProblemType.残留日文 in find_type:
            pre_dst_jp_chars = contains_japanese(pre_dst)
            post_dst_jp_chars = contains_japanese(post_dst)
            if pre_dst_jp_chars != "" and post_dst_jp_chars != "":
                problem_list.append(f"残留日文：{post_dst_jp_chars}")
        if CProblemType.丢失换行 in find_type and n_symbol != "":
            if pre_src.count(n_symbol) > post_dst.count(n_symbol):
                problem_list.append("丢失换行")
        if CProblemType.多加换行 in find_type and n_symbol != "":
            if pre_src.count(n_symbol) < post_dst.count(n_symbol):
                problem_list.append("多加换行")
        if CProblemType.比日文长 in find_type or CProblemType.比日文长严格 in find_type:
            len_beta = 1.3
            min_diff=8
            if CProblemType.比日文长严格 in find_type:
                len_beta = 1.0
                min_diff=0
            if len(post_dst) > len(pre_src) * len_beta and len(post_dst) - len(pre_src) >= min_diff:
                problem_list.append(
                    f"比日文长：{round(len(post_dst)/max(len(pre_src),0.1),1)}倍({len(post_dst)-len(pre_src)}字符)"

                )
        if CProblemType.字典使用 in find_type:
            if gpt_dict is not None and (val := gpt_dict.check_dic_use(post_dst, tran)):
                problem_list.append(f"字典使用：{val}")
        if CProblemType.引入英文 in find_type:
            if not contains_english(post_src) and contains_english(pre_dst):
                eng_chars = contains_english(post_dst)
                if len(eng_chars)>4:
                    problem_list.append(f"引入英文：{eng_chars}")
        if CProblemType.语言不通 in find_type:
            if "zh" in projectConfig.target_lang:
                if not is_all_gbk(pre_dst):
                    non_gbk_whites=["♪","♥"]
                    non_gbk_chars = is_all_gbk(post_dst)
                    for non_gbk_white in non_gbk_whites:
                        non_gbk_chars = non_gbk_chars.replace(non_gbk_white,"")
                    if non_gbk_chars !="":
                        problem_list.append(f"语言不通-非GBK：{non_gbk_chars}")
        if CProblemType.缺控制符 in find_type:
            control_list_src = extract_control_substrings(pre_src)
            control_list_pre_dst = extract_control_substrings(pre_dst)
            control_list_post_dst = extract_control_substrings(post_dst)
            lost_list=[]
            for control_src in control_list_src:
                if (
                    control_src not in control_list_pre_dst
                    and control_src not in control_list_post_dst
                ):
                    lost_list.append(control_src)
            if lost_list:
                problem_list.append(f"缺控制符：{' '.join(lost_list)}")
        if CProblemType.独白男他 in find_type:
            if tran.speaker == "" and "他" in post_dst:
                if not any(exclude in post_dst for exclude in MONOLOGUE_MALE_HE_EXCLUDES):
                    problem_list.append("独白男他")

        if arinashi_dict != {}:
            for key, value in arinashi_dict.items():
                if key not in pre_src and value in post_dst:
                    problem_list.append(f"本无 {key} 译有 {value}")
                if key in pre_src and value not in post_dst:
                    problem_list.append(f"本有 {key} 译无 {value}")

        if "(Failed)" in post_dst:
            problem_list.append("翻译失败")

        if problem_list:
            tran.problem += ", ".join(problem_list)
