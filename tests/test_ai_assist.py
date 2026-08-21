from __future__ import annotations

import os
import sys
import tempfile
import unittest

import orjson
from yaml import safe_dump, safe_load

from GalTransl.AIAssist.service import AIAssistService
from GalTransl.AIAssist.project_analysis import ProjectAnalysisService
from GalTransl.AIAssist.config import AIAssistConfigurationError
from GalTransl.CSentense import CSentense
from plugins.text_ai_assist_preprocess.text_ai_assist_preprocess import (
    AIAssistPreprocess,
)


FIXTURE_SERVER = os.path.join(
    os.path.dirname(__file__), "fixtures", "fake_ai_app_server.py"
)


def project_config() -> dict:
    return {
        "backendSpecific": {"OpenAI-Compatible": {"tokens": []}},
        "aiAssist": {
            "enabled": True,
            "provider": "app-server",
            "model": "gpt-5.6-luna",
            "reasoningEffort": "max",
            "timeoutSeconds": 10,
            "providerOptions": {
                "app-server": {
                    "command": sys.executable,
                    "args": ["-u", FIXTURE_SERVER],
                    "transport": "stdio",
                    "validateModel": True,
                }
            },
        },
        "plugin": {"filePlugin": "file_galtransl_json", "textPlugins": []},
        "common": {"language": "zh-tw", "linebreakSymbol": "auto"},
        "problemAnalyze": {"problemList": []},
        "dictionary": {
            "defaultDictFolder": "Dict",
            "sortDict": True,
            "usePreDictInName": False,
            "preDict": [],
            "postDict": [],
            "gpt.dict": [],
        },
        "proxy": {"enableProxy": False, "proxies": []},
    }


class AIAssistTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.project_dir = self.tmp.name
        os.makedirs(os.path.join(self.project_dir, "transl_cache"), exist_ok=True)
        os.makedirs(os.path.join(self.project_dir, "gt_input"), exist_ok=True)
        self.config = project_config()
        with open(os.path.join(self.project_dir, "config.yaml"), "w", encoding="utf-8") as stream:
            safe_dump(self.config, stream, allow_unicode=True, sort_keys=False)
        self.cache_path = os.path.join(self.project_dir, "transl_cache", "scene.json")
        with open(os.path.join(self.project_dir, "gt_input", "scene.json"), "wb") as stream:
            stream.write(
                orjson.dumps(
                    [
                        {"index": 1, "name": "凜", "message": "拓也先生、おはよう"},
                        {"index": 2, "name": "拓也", "message": "凜、ありがとう"},
                        {"index": 3, "message": "凜は部屋を出た"},
                        {"index": 4, "name": "凜", "message": "セックスの話"},
                    ]
                )
            )
        with open(self.cache_path, "wb") as stream:
            stream.write(
                orjson.dumps(
                    [
                        {
                            "index": 7,
                            "name": "凜",
                            "pre_src": "おはよう",
                            "post_src": "おはよう",
                            "pre_dst": "早安",
                            "proofread_dst": "",
                            "problem": "方向風險:授受",
                            "trans_by": "MiniMax",
                            "proofread_by": "",
                            "post_dst_preview": "早安",
                        }
                    ],
                    option=orjson.OPT_INDENT_2,
                )
            )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    async def test_app_server_status_and_repair_apply(self) -> None:
        service = AIAssistService(self.project_dir, self.config)
        status = await service.status()
        self.assertTrue(status["available"])
        self.assertEqual(status["model"], "gpt-5.6-luna")
        self.assertIn("max", status["supportedReasoningEfforts"])

        review = await service.review(
            [{"filename": "scene.json", "index": 7}], mode="repair"
        )
        proposal = review["proposals"][0]
        self.assertEqual(proposal["action"], "replace")
        self.assertEqual(proposal["suggestedText"], "早安（AI修正）")

        result = service.apply(
            [proposal], mode="repair", config_name="config.yaml"
        )
        self.assertEqual(result["applied"], [{"filename": "scene.json", "index": 7}])
        with open(self.cache_path, "rb") as stream:
            entry = orjson.loads(stream.read())[0]
        self.assertEqual(entry["pre_dst"], "早安")
        self.assertEqual(entry["proofread_dst"], "早安（AI修正）")
        self.assertIn("AI Assist:app-server:gpt-5.6-luna:max", entry["proofread_by"])

    async def test_preprocess_apply_writes_sidecar_and_enables_plugin(self) -> None:
        service = AIAssistService(self.project_dir, self.config)
        review = await service.review(
            [{"filename": "scene.json", "index": 7}], mode="preprocess"
        )
        proposal = review["proposals"][0]
        self.assertEqual(proposal["action"], "replace")
        result = service.apply(
            [proposal], mode="preprocess", config_name="config.yaml"
        )
        self.assertEqual(len(result["applied"]), 1)
        self.assertTrue(os.path.isfile(result["overrideFile"]))
        with open(os.path.join(self.project_dir, "config.yaml"), encoding="utf-8") as stream:
            saved_config = safe_load(stream)
        self.assertIn(
            "text_ai_assist_preprocess", saved_config["plugin"]["textPlugins"]
        )
        plugin = AIAssistPreprocess()
        plugin.gtp_init({}, {"project_dir": self.project_dir})
        sentence = CSentense("おはよう", "凜", 7)
        plugin.after_src_processed(sentence)
        self.assertEqual(sentence.post_src, "おはよう、補足")

    async def test_model_catalog_can_be_disabled_for_compatible_server(self) -> None:
        options = self.config["aiAssist"]["providerOptions"]["app-server"]
        options["args"] = ["-u", FIXTURE_SERVER, "--no-model-list"]
        options["validateModel"] = False
        service = AIAssistService(self.project_dir, self.config)
        status = await service.status()
        self.assertTrue(status["available"])
        review = await service.review(
            [{"filename": "scene.json", "index": 7}], mode="repair"
        )
        self.assertEqual(review["proposals"][0]["action"], "replace")

    async def test_project_analysis_generates_and_publishes_all_artifacts(self) -> None:
        analysis = ProjectAnalysisService(
            self.project_dir, self.config, "config.yaml"
        )
        published_files: list[str] = []
        for artifact in ("address", "pov", "route", "dictionary"):
            draft = await analysis.generate(artifact)
            self.assertEqual(draft["artifact"], artifact)
            self.assertEqual(draft["stats"]["restrictedSkipped"], 1)
            self.assertEqual(len(draft["items"]), 1)
            self.assertEqual(draft["items"][0]["validationErrors"], [])
            result = analysis.publish(artifact, [draft["items"][0]])
            self.assertEqual(len(result["published"]), 1)
            published_files.extend(result["files"])

        self.assertTrue(os.path.isfile(os.path.join(self.project_dir, "稱呼表.csv")))
        self.assertTrue(os.path.isfile(os.path.join(self.project_dir, "视角表.csv")))
        self.assertTrue(os.path.isfile(os.path.join(self.project_dir, "路线图.json")))
        self.assertTrue(any(path.endswith("GPT字典.txt") for path in published_files))
        with open(os.path.join(self.project_dir, "config.yaml"), encoding="utf-8") as stream:
            saved_config = safe_load(stream)
        self.assertIn(
            "text_speaker_address_check", saved_config["plugin"]["textPlugins"]
        )

    async def test_project_analysis_requires_explicit_r_release(self) -> None:
        analysis = ProjectAnalysisService(self.project_dir, self.config, "config.yaml")
        with self.assertRaises(AIAssistConfigurationError):
            await analysis.generate("address", allow_restricted=True)

    async def test_project_analysis_rejects_stale_draft(self) -> None:
        analysis = ProjectAnalysisService(self.project_dir, self.config, "config.yaml")
        draft = await analysis.generate("pov")
        input_path = os.path.join(self.project_dir, "gt_input", "scene.json")
        with open(input_path, "rb") as stream:
            rows = orjson.loads(stream.read())
        rows.append({"index": 5, "message": "追加された行"})
        with open(input_path, "wb") as stream:
            stream.write(orjson.dumps(rows))
        with self.assertRaises(AIAssistConfigurationError):
            analysis.publish("pov", [draft["items"][0]])


if __name__ == "__main__":
    unittest.main()


class FakeScanProvider:
    """text scan 用假 provider：R 判定看關鍵詞，terms 固定含一個幻覺詞。"""

    def __init__(self, config, options) -> None:
        self.config = config
        self.options = options

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None

    async def status(self):
        return {"provider": "fake-scan", "available": True}

    async def generate_json(self, *, system_prompt, user_prompt, output_schema):
        rating = "R" if "セックス" in user_prompt else "G"
        return {"rating": rating, "terms": ["ありがとう", "凜", "幻覺詞"]}


class AIScanTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.project_dir = self.tmp.name
        os.makedirs(os.path.join(self.project_dir, "gt_input"), exist_ok=True)
        self.config = project_config()
        self.config["aiAssist"]["provider"] = "fake-scan"
        self.config["aiAssist"]["scan"] = {"windowLines": 2}
        with open(os.path.join(self.project_dir, "config.yaml"), "w", encoding="utf-8") as stream:
            safe_dump(self.config, stream, allow_unicode=True, sort_keys=False)
        with open(os.path.join(self.project_dir, "gt_input", "scene.json"), "wb") as stream:
            stream.write(
                orjson.dumps(
                    [
                        {"index": 1, "name": "凜", "message": "拓也先生、おはよう"},
                        {"index": 2, "name": "拓也", "message": "凜、ありがとう"},
                        {"index": 3, "message": "凜は部屋を出た"},
                        {"index": 4, "name": "凜", "message": "セックスの話"},
                    ]
                )
            )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _wait(self, manager) -> dict:
        import time

        for _ in range(100):
            status = manager.status(self.project_dir)
            if status["status"] in {"completed", "failed", "stopped"}:
                return status
            time.sleep(0.05)
        raise AssertionError("scan did not finish in time")

    def test_scan_ratings_terms_and_hallucination_filter(self) -> None:
        from GalTransl.AIAssist.providers.base import register_provider
        from GalTransl.AIAssist.scan import ScanJobManager, load_scan_results

        register_provider("fake-scan", FakeScanProvider)
        manager = ScanJobManager()
        manager.start(self.project_dir, self.config, "config.yaml", None)
        status = self._wait(manager)
        self.assertEqual(status["status"], "completed")
        self.assertEqual(status["total_windows"], 2)
        self.assertEqual(status["failed_windows"], 0)

        results = load_scan_results(self.project_dir, self.config)
        ratings = results["ratings"]["scene.json"]
        self.assertEqual(ratings["1"], "G")
        self.assertEqual(ratings["2"], "G")
        self.assertEqual(ratings["3"], "R")
        self.assertEqual(ratings["4"], "R")
        terms = {item["term"]: item for item in results["terms"]}
        # ありがとう 只出現在第一窗；單字詞（凜）與幻覺詞（不在原文）都被過濾
        self.assertIn("ありがとう", terms)
        self.assertEqual(terms["ありがとう"]["count"], 1)
        self.assertNotIn("凜", terms)
        self.assertNotIn("幻覺詞", terms)

    def test_scan_file_filter_matches_cache_stem(self) -> None:
        from GalTransl.AIAssist.corpus import load_project_corpus
        from GalTransl.AIAssist.scan import build_windows

        corpus = load_project_corpus(self.project_dir, "config.yaml")
        windows = build_windows(corpus.lines, 2, ["scene.json"])
        self.assertEqual(len(windows), 2)
        windows = build_windows(corpus.lines, 2, ["scene.txt"])  # 去副檔名比對
        self.assertEqual(len(windows), 2)
        windows = build_windows(corpus.lines, 2, ["other.json"])
        self.assertEqual(len(windows), 0)

    def test_lexicon_forces_r_even_when_provider_fails(self) -> None:
        from GalTransl.AIAssist.providers.base import register_provider
        from GalTransl.AIAssist.scan import ScanJobManager, load_scan_results

        class BrokenProvider(FakeScanProvider):
            async def generate_json(self, *, system_prompt, user_prompt, output_schema):
                raise RuntimeError("backend down")

        register_provider("fake-scan", BrokenProvider)
        manager = ScanJobManager()
        manager.start(self.project_dir, self.config, "config.yaml", None)
        status = self._wait(manager)
        self.assertEqual(status["status"], "completed")
        self.assertEqual(status["failed_windows"], 2)
        results = load_scan_results(self.project_dir, self.config)
        ratings = results["ratings"]["scene.json"]
        # failClosed 預設 true：判不了一律 R
        self.assertEqual(set(ratings.values()), {"R"})
