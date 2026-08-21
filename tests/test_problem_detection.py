import os
import tempfile
import unittest

from yaml import safe_dump

from GalTransl.AIAssist.cache_editor import refresh_cache_entries
from GalTransl.ConfigHelper import CProblemType
from GalTransl.CSentense import CSentense
from GalTransl.Dictionary import (
    CBasicDicElement,
    CGptDict,
    lint_gpt_dictionary_text,
)
from GalTransl.Problem import find_problems


class _ProblemConfig:
    target_lang = "zh-tw"

    def __init__(self, *problem_types: CProblemType) -> None:
        self.problem_types = list(problem_types)

    def getProblemAnalyzeArinashiDict(self):
        return {}

    def getProblemAnalyzeConfig(self, key):
        return self.problem_types if key == "problemList" else []

    def getlbSymbol(self):
        return "auto"


def _sentence(source: str, raw: str, final: str | None = None) -> CSentense:
    sentence = CSentense(source, "", 1)
    sentence.post_src = source
    sentence.pre_dst = raw
    sentence.post_dst = raw if final is None else final
    return sentence


class ProblemDetectionTests(unittest.TestCase):
    def test_gpt_dictionary_lint_rejects_empty_slash_alternatives(self) -> None:
        errors = lint_gpt_dictionary_text(
            "用語\t/\n末尾\t正確/\n連續\t甲//乙\n"
        )
        self.assertEqual(
            [item["code"] for item in errors],
            ["empty_alternative", "empty_alternative", "empty_alternative"],
        )

    def test_gpt_dictionary_lint_rejects_conflicting_source(self) -> None:
        errors = lint_gpt_dictionary_text("用語\t正確\n用語\t另一譯法\n")
        self.assertEqual(errors[-1]["code"], "conflicting_source")

    def test_loader_skips_invalid_and_cross_file_conflicting_entries(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            first = os.path.join(temp_dir, "first.txt")
            second = os.path.join(temp_dir, "second.txt")
            with open(first, "w", encoding="utf-8") as stream:
                stream.write("壞詞\t/\n用語\t正確\n")
            with open(second, "w", encoding="utf-8") as stream:
                stream.write("用語\t衝突\n")
            dictionary = CGptDict([first, second])
            self.assertEqual(dictionary.get_dst("壞詞"), "")
            self.assertEqual(dictionary.get_dst("用語"), "正確")

    def test_dictionary_check_uses_final_translation(self) -> None:
        dictionary = CGptDict([])
        dictionary._dic_list = [
            CBasicDicElement("用語", "正確", dic_name="測試字典")
        ]
        sentence = _sentence("用語です", "正確", "/")
        find_problems(
            [sentence], _ProblemConfig(CProblemType.字典使用), dictionary
        )
        self.assertIn("譯後處理破壞", sentence.problem)

    def test_dictionary_check_flags_literal_alternative_separator(self) -> None:
        dictionary = CGptDict([])
        dictionary._dic_list = [
            CBasicDicElement("用語", "正確/替代", dic_name="測試字典")
        ]
        sentence = _sentence("用語です", "正確/替代")
        find_problems(
            [sentence], _ProblemConfig(CProblemType.字典使用), dictionary
        )
        self.assertIn("候選分隔符直出", sentence.problem)

    def test_dictionary_check_accepts_one_valid_alternative(self) -> None:
        dictionary = CGptDict([])
        dictionary._dic_list = [
            CBasicDicElement("用語", "正確/替代", dic_name="測試字典")
        ]
        sentence = _sentence("用語です", "替代")
        find_problems(
            [sentence], _ProblemConfig(CProblemType.字典使用), dictionary
        )
        self.assertEqual(sentence.problem, "")

    def test_symbol_only_translation_is_collapse(self) -> None:
        sentence = _sentence("これは重要な説明です", "/")
        find_problems(
            [sentence], _ProblemConfig(CProblemType.译文崩坏), CGptDict([])
        )
        self.assertIn("译文崩坏：僅剩符號", sentence.problem)

    def test_fullwidth_alphanumeric_change_is_reported(self) -> None:
        sentence = _sentence("Ｖｅｒ１．０を起動する", "啟動 Ver1.0")
        find_problems(
            [sentence], _ProblemConfig(CProblemType.全半角不一致), CGptDict([])
        )
        self.assertIn("全半角不一致", sentence.problem)
        self.assertIn("Ｖｅｒ１→Ver1", sentence.problem)

    def test_normal_localized_punctuation_does_not_trigger_width_check(self) -> None:
        sentence = _sentence("「テスト」", "「測試」")
        find_problems(
            [sentence], _ProblemConfig(CProblemType.全半角不一致), CGptDict([])
        )
        self.assertEqual(sentence.problem, "")

    def test_halfwidth_alphanumeric_change_is_reported(self) -> None:
        sentence = _sentence("Ver2を起動する", "啟動Ｖｅｒ２")
        find_problems(
            [sentence], _ProblemConfig(CProblemType.全半角不一致), CGptDict([])
        )
        self.assertIn("Ver2→Ｖｅｒ２", sentence.problem)


class PluginRefreshTests(unittest.TestCase):
    def test_cache_refresh_reruns_enabled_problem_plugin(self) -> None:
        with tempfile.TemporaryDirectory() as project_dir:
            config = {
                "common": {"language": "zh-tw", "linebreakSymbol": "auto"},
                "proxy": {"enableProxy": False, "proxies": []},
                "plugin": {
                    "filePlugin": "file_galtransl_json",
                    "textPlugins": ["text_monologue_pronoun_check"],
                },
                "problemAnalyze": {"problemList": []},
                "dictionary": {
                    "defaultDictFolder": "Dict",
                    "sortDict": True,
                    "usePreDictInName": False,
                    "preDict": [],
                    "postDict": [],
                    "gpt.dict": [],
                },
            }
            with open(
                os.path.join(project_dir, "config.yaml"), "w", encoding="utf-8"
            ) as stream:
                safe_dump(config, stream, allow_unicode=True, sort_keys=False)

            entries = [
                {
                    "index": 1,
                    "name": "",
                    "pre_src": "雨が降っている。",
                    "post_src": "雨が降っている。",
                    "pre_dst": "我正在淋雨。",
                    "proofread_dst": "",
                }
            ]
            refreshed = refresh_cache_entries(project_dir, "config.yaml", entries)
            self.assertIn("獨白超譯人稱", refreshed[0]["problem"])


if __name__ == "__main__":
    unittest.main()
