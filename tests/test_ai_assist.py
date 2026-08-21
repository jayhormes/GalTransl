from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import unittest

import orjson
from yaml import safe_dump, safe_load

from GalTransl.AIAssist.service import AIAssistService
from GalTransl.AIAssist.project_analysis import (
    ProjectAnalysisJobManager,
    ProjectAnalysisService,
)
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

    async def test_project_analysis_lists_all_artifacts_while_disabled(self) -> None:
        self.config["aiAssist"]["enabled"] = False
        analysis = ProjectAnalysisService(
            self.project_dir, self.config, "config.yaml"
        )

        result = analysis.list_drafts()

        self.assertFalse(result["enabled"])
        self.assertEqual(
            [item["type"] for item in result["artifacts"]],
            ["address", "pov", "route", "dictionary"],
        )
        with self.assertRaises(AIAssistConfigurationError):
            await analysis.generate("address")

    async def test_project_analysis_background_job_reports_telemetry(self) -> None:
        manager = ProjectAnalysisJobManager()
        started = manager.start(
            self.project_dir, self.config, "config.yaml", "address"
        )
        self.assertIn(started["status"], {"pending", "running", "completed"})
        self.assertTrue(started["job_id"])

        for _ in range(200):
            status = manager.status(self.project_dir)
            if status["status"] in {"completed", "failed", "stopped"}:
                break
            await asyncio.sleep(0.05)
        else:
            self.fail("project analysis job did not finish in time")

        self.assertEqual(status["status"], "completed", status.get("error"))
        self.assertEqual(status["progress_percent"], 100)
        self.assertEqual(status["completed_units"], status["total_units"])
        self.assertEqual(status["unit_label"], "步驟")
        self.assertGreaterEqual(status["elapsed_seconds"], 0)
        self.assertTrue(status["logs"])
        self.assertEqual(status["items_found"], 1)

    async def test_project_analysis_background_job_cancels_active_request(self) -> None:
        from GalTransl.AIAssist.providers.base import register_provider

        class SlowAnalysisProvider:
            def __init__(self, config, options) -> None:
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb) -> None:
                return None

            async def generate_json(self, *, system_prompt, user_prompt, output_schema):
                await asyncio.sleep(5)
                return {"items": []}

        register_provider("slow-analysis", SlowAnalysisProvider)
        self.config["aiAssist"]["provider"] = "slow-analysis"
        manager = ProjectAnalysisJobManager()
        manager.start(self.project_dir, self.config, "config.yaml", "address")

        for _ in range(100):
            status = manager.status(self.project_dir)
            if str(status.get("stage", "")).startswith("等待 AI 模型回應"):
                break
            await asyncio.sleep(0.05)
        else:
            self.fail("project analysis job did not reach the provider request")

        requested = manager.stop(self.project_dir)
        self.assertTrue(requested["stop_requested"])
        for _ in range(100):
            status = manager.status(self.project_dir)
            if status["status"] in {"completed", "failed", "stopped"}:
                break
            await asyncio.sleep(0.05)
        self.assertEqual(status["status"], "stopped", status.get("error"))
        self.assertTrue(any("停止" in entry["message"] for entry in status["logs"]))
        self.assertFalse(
            os.path.isfile(
                os.path.join(
                    self.project_dir,
                    "transl_cache",
                    ".ai_assist",
                    "drafts",
                    "address.json",
                )
            )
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
        self.assertEqual(status["completed_units"], 2)
        self.assertEqual(status["total_units"], 2)
        self.assertEqual(status["progress_percent"], 100)
        self.assertEqual(status["unit_label"], "窗")
        self.assertGreaterEqual(status["units_per_minute"], 0)
        self.assertTrue(status["logs"])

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

    def test_scan_can_stop_active_request_and_keep_partial_results(self) -> None:
        import time
        from GalTransl.AIAssist.providers.base import register_provider
        from GalTransl.AIAssist.scan import ScanJobManager, load_scan_results

        class SlowScanProvider(FakeScanProvider):
            async def generate_json(self, *, system_prompt, user_prompt, output_schema):
                await asyncio.sleep(5)
                return await super().generate_json(
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    output_schema=output_schema,
                )

        register_provider("fake-scan", FakeScanProvider)
        initial_manager = ScanJobManager()
        initial_manager.start(self.project_dir, self.config, "config.yaml", None)
        initial_status = self._wait(initial_manager)
        self.assertEqual(initial_status["status"], "completed")
        initial_ratings = load_scan_results(self.project_dir, self.config)["ratings"]

        register_provider("slow-scan", SlowScanProvider)
        self.config["aiAssist"]["provider"] = "slow-scan"
        manager = ScanJobManager()
        manager.start(self.project_dir, self.config, "config.yaml", None)
        for _ in range(100):
            status = manager.status(self.project_dir)
            if status.get("stage") == "分析文本視窗":
                break
            time.sleep(0.05)
        else:
            self.fail("scan did not reach the provider request")

        requested = manager.stop(self.project_dir)
        self.assertTrue(requested["stop_requested"])
        status = self._wait(manager)
        self.assertEqual(status["status"], "stopped", status.get("error"))
        self.assertEqual(status["completed_units"], 0)
        self.assertTrue(any("取消" in entry["message"] for entry in status["logs"]))
        self.assertEqual(
            load_scan_results(self.project_dir, self.config)["ratings"],
            initial_ratings,
        )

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


class ScanAggregationTests(unittest.TestCase):
    """全文回查（逐行長詞 span 優先）與 canonical 聚合的確定性單元測試。"""

    class _Line:
        def __init__(self, filename, index, text):
            self.filename, self.index, self.text = filename, index, text

    def test_recount_per_line_longest_span_first(self) -> None:
        from GalTransl.AIAssist.scan import recount_terms

        lines = [
            self._Line("a.json", 1, "オチンチンを触る"),
            self._Line("a.json", 2, "チンチンが痛い"),
        ]
        stats = recount_terms(lines, {"オチンチン", "チンチン"}, max_examples=5)
        # 父詞在 A 行命中；子詞在 A 行被覆蓋（contained）、在 B 行獨立出現
        self.assertEqual(stats["オチンチン"]["occurrence"], 1)
        self.assertEqual(stats["チンチン"]["occurrence"], 1)
        self.assertEqual(stats["チンチン"]["contained"], 1)
        self.assertEqual(stats["チンチン"]["examples"][0]["filename"], "a.json")
        self.assertEqual(stats["チンチン"]["examples"][0]["index"], 2)

    def test_recount_drops_pure_prefix_via_aggregation(self) -> None:
        from GalTransl.AIAssist.scan import _aggregate_candidates

        lines = [self._Line("a.json", 1, "オチンチンを触る")]
        files_section = {
            "a.json": {
                "オチンチン": {"count": 1, "examples": [1]},
                "オチンチ": {"count": 1, "examples": [1]},  # 殘缺前綴：只以子串形式出現
            }
        }
        out = _aggregate_candidates(files_section, lines, set(), 5, with_types=False)
        terms = [item["term"] for item in out]
        self.assertIn("オチンチン", terms)
        self.assertNotIn("オチンチ", terms)

    def test_canonical_merges_fullwidth_alnum_only(self) -> None:
        from GalTransl.AIAssist.scan import _aggregate_candidates, canonical_term

        self.assertEqual(canonical_term("Ｖｅｒ１"), "Ver1")
        self.assertEqual(canonical_term("ﾊｰﾄ"), "ﾊｰﾄ")  # 半形假名不動
        lines = [
            self._Line("a.json", 1, "Ｖｅｒ１を起動した"),
            self._Line("a.json", 2, "Ver1 is ready"),
        ]
        files_section = {
            "a.json": {
                "Ｖｅｒ１": {"count": 2, "examples": [1]},
                "Ver1": {"count": 1, "examples": [2]},
            }
        }
        out = _aggregate_candidates(files_section, lines, set(), 5, with_types=False)
        self.assertEqual(len(out), 1)
        entry = out[0]
        self.assertEqual(entry["canonical"], "Ver1")
        self.assertEqual(entry["term"], "Ｖｅｒ１")  # 顯示採多數 surface
        self.assertEqual(entry["count"], 2)  # 兩行各一次真實出現
        self.assertEqual(set(entry["surface_forms"]), {"Ｖｅｒ１", "Ver1"})


class FakeEntityProvider:
    def __init__(self, config, options) -> None:
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None

    async def status(self):
        return {"available": True}

    async def generate_json(self, *, system_prompt, user_prompt, output_schema):
        return {"terms": [
            {"term": "セックス学園", "type": "location"},
            {"term": "拓也", "type": "person"},          # 只出現在說話者欄，經注入後可命中
            {"term": "不存在的幻覺城", "type": "location"},
            {"term": "おはよう", "type": "greeting"},     # 非法 type
        ]}


class AIScanEntityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.project_dir = self.tmp.name
        os.makedirs(os.path.join(self.project_dir, "gt_input"), exist_ok=True)
        self.config = project_config()
        self.config["aiAssist"]["provider"] = "fake-entity"
        self.config["aiAssist"]["scan"] = {"entityWindowLines": 4}
        with open(os.path.join(self.project_dir, "config.yaml"), "w", encoding="utf-8") as stream:
            safe_dump(self.config, stream, allow_unicode=True, sort_keys=False)
        with open(os.path.join(self.project_dir, "gt_input", "scene.json"), "wb") as stream:
            stream.write(orjson.dumps([
                {"index": 1, "name": "拓也", "message": "セックス学園へようこそ"},
                {"index": 2, "name": "凜", "message": "おはようございます"},
            ]))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_entity_mode_extracts_types_and_filters(self) -> None:
        import time
        from GalTransl.AIAssist.providers.base import register_provider
        from GalTransl.AIAssist.scan import ScanJobManager, load_scan_results

        register_provider("fake-entity", FakeEntityProvider)
        manager = ScanJobManager()
        manager.start(self.project_dir, self.config, "config.yaml", None, mode="entity_terms")
        for _ in range(100):
            status = manager.status(self.project_dir)
            if status["status"] in {"completed", "failed", "stopped"}:
                break
            time.sleep(0.05)
        self.assertEqual(status["status"], "completed")
        self.assertEqual(status["mode"], "entity_terms")

        results = load_scan_results(self.project_dir, self.config)
        entities = {item["term"]: item for item in results["entities"]}
        self.assertIn("セックス学園", entities)
        self.assertEqual(entities["セックス学園"]["type"], "location")
        self.assertNotIn("不存在的幻覺城", entities)  # 幻覺過濾
        self.assertNotIn("おはよう", entities)  # 非法 type
        # 拓也 只在說話者欄出現：注入文本可命中視窗，但全文回查於 message 無出現 → 不進清單
        self.assertNotIn("拓也", entities)
        # rating/terms 結果不受 entity 模式影響
        self.assertEqual(results["terms"], [])


class ScanProtectedFilterTests(unittest.TestCase):
    def test_protected_fragments_rejected(self) -> None:
        from GalTransl.AIAssist.scan import build_protected, filter_terms, filter_entity_terms

        protected = build_protected({"protectedPatterns": []})
        text = "*0Aハート<ruby>べり{name}のセリフ、ぬぷぬぷ%sと$var1"
        kept = filter_terms(["*0Aハート", "<ruby>", "{name}", "ぬぷぬぷ", "%sと", "$var1"], text, protected)
        self.assertEqual(kept, ["ぬぷぬぷ"])
        ents = filter_entity_terms(
            [{"term": "*0Aハート", "type": "item"}, {"term": "ぬぷぬぷ", "type": "item"}],
            text, protected)
        self.assertEqual([e["term"] for e in ents], ["ぬぷぬぷ"])

    def test_protected_patterns_config_additive(self) -> None:
        from GalTransl.AIAssist.scan import build_protected, filter_terms

        protected = build_protected({"protectedPatterns": [r"＠[぀-ゟ]+"]})
        text = "＠なまえ様の店で待つハート様"
        kept = filter_terms(["＠なまえ様", "ハート様"], text, protected)
        self.assertEqual(kept, ["ハート様"])

    def test_natural_japanese_brackets_not_rejected(self) -> None:
        from GalTransl.AIAssist.scan import build_protected, filter_terms

        protected = build_protected({"protectedPatterns": []})
        text = "「ぬぷぬぷ」と・される、５／７の件"
        kept = filter_terms(["「ぬぷぬぷ」", "５／７"], text, protected)
        self.assertEqual(kept, ["「ぬぷぬぷ」", "５／７"])


class BackendProfileMappingTests(unittest.TestCase):
    def _base(self) -> dict:
        return {"aiAssist": {"enabled": True, "provider": "app-server",
                             "model": "gpt-5.6-luna", "reasoningEffort": "max"}}

    def test_openai_compatible_profile_maps_endpoint_key_model(self) -> None:
        from GalTransl.AIAssist.config import apply_backend_profile_to_ai_assist, load_ai_assist_config

        profile = {"OpenAI-Compatible": {"tokens": [
            {"token": "sk-abc", "endpoint": "https://api.minimax.io", "modelName": "MiniMax-M3"}]}}
        merged = apply_backend_profile_to_ai_assist(self._base(), profile, "minimax")
        config = load_ai_assist_config(merged)
        self.assertEqual(config["provider"], "openai-compatible")
        self.assertEqual(config["model"], "MiniMax-M3")
        options = config["providerOptions"]["openai-compatible"]
        self.assertEqual(options["endpoint"], "https://api.minimax.io/v1")
        self.assertEqual(options["apiKey"], "sk-abc")
        self.assertTrue(options["responseFormat"])  # schema 優先，端點不支援時 provider 自動退回
        self.assertFalse(options["sendReasoningEffort"])

    def test_chat_completions_suffix_normalized(self) -> None:
        from GalTransl.AIAssist.config import _normalize_openai_endpoint

        self.assertEqual(_normalize_openai_endpoint("http://x/v1/chat/completions"), "http://x/v1")
        self.assertEqual(_normalize_openai_endpoint("http://127.0.0.1:8080"), "http://127.0.0.1:8080/v1")
        self.assertEqual(_normalize_openai_endpoint("http://127.0.0.1:8080/v1/"), "http://127.0.0.1:8080/v1")

    def test_app_server_profile_takes_priority(self) -> None:
        from GalTransl.AIAssist.config import apply_backend_profile_to_ai_assist, load_ai_assist_config

        profile = {
            "AppServer": {"command": "codex", "args": ["app-server"],
                          "model": "gpt-5.6-luna", "reasoningEffort": "max",
                          "validateModel": True},
            "OpenAI-Compatible": {"tokens": [
                {"token": "sk-x", "endpoint": "http://127.0.0.1:8080", "modelName": "q"}]},
        }
        base = {"aiAssist": {"enabled": True, "provider": "openai-compatible",
                             "model": "other", "reasoningEffort": "low"}}
        merged = apply_backend_profile_to_ai_assist(base, profile, "codex")
        config = load_ai_assist_config(merged)
        self.assertEqual(config["provider"], "app-server")
        self.assertEqual(config["model"], "gpt-5.6-luna")
        self.assertEqual(config["reasoningEffort"], "max")
        options = config["providerOptions"]["app-server"]
        self.assertEqual(options["command"], "codex")
        self.assertEqual(options["args"], ["app-server"])
        self.assertEqual(options["transport"], "stdio")
        self.assertTrue(options["validateModel"])

    def test_app_server_profile_keeps_project_model_when_unset(self) -> None:
        from GalTransl.AIAssist.config import apply_backend_profile_to_ai_assist, load_ai_assist_config

        profile = {"AppServer": {"command": "codex", "args": ["app-server"]}}
        merged = apply_backend_profile_to_ai_assist(self._base(), profile, "codex")
        config = load_ai_assist_config(merged)
        self.assertEqual(config["provider"], "app-server")
        self.assertEqual(config["model"], "gpt-5.6-luna")
        self.assertEqual(config["reasoningEffort"], "max")

    def test_sakura_profile_fallback(self) -> None:
        from GalTransl.AIAssist.config import apply_backend_profile_to_ai_assist, load_ai_assist_config

        profile = {"SakuraLLM": {"endpoints": ["http://192.168.1.109:8081"], "rewriteModelName": ""}}
        merged = apply_backend_profile_to_ai_assist(self._base(), profile, "14B")
        config = load_ai_assist_config(merged)
        options = config["providerOptions"]["openai-compatible"]
        self.assertEqual(options["endpoint"], "http://192.168.1.109:8081/v1")
        self.assertEqual(config["model"], "sakura")

    def test_profile_without_endpoint_rejected(self) -> None:
        from GalTransl.AIAssist.config import apply_backend_profile_to_ai_assist

        with self.assertRaises(AIAssistConfigurationError):
            apply_backend_profile_to_ai_assist(self._base(), {"OpenAI-Compatible": {"tokens": []}}, "空")

    def test_profile_apply_preserves_custom_max_tokens(self) -> None:
        from GalTransl.AIAssist.config import apply_backend_profile_to_ai_assist, load_ai_assist_config

        base = self._base()
        base["aiAssist"]["providerOptions"] = {"openai-compatible": {"maxTokens": 30000}}
        profile = {"OpenAI-Compatible": {"tokens": [
            {"token": "k", "endpoint": "http://127.0.0.1:8080", "modelName": "q"}]}}
        merged = apply_backend_profile_to_ai_assist(base, profile, "9B")
        config = load_ai_assist_config(merged)
        self.assertEqual(
            config["providerOptions"]["openai-compatible"]["maxTokens"], 30000
        )

    def test_original_config_not_mutated(self) -> None:
        from GalTransl.AIAssist.config import apply_backend_profile_to_ai_assist

        base = self._base()
        profile = {"OpenAI-Compatible": {"tokens": [
            {"token": "k", "endpoint": "http://127.0.0.1:8080", "modelName": "q"}]}}
        apply_backend_profile_to_ai_assist(base, profile, "9B")
        self.assertEqual(base["aiAssist"]["provider"], "app-server")


class OpenAICompatibleParsingTests(unittest.TestCase):
    def test_parse_variants(self) -> None:
        from GalTransl.AIAssist.providers.openai_compatible import parse_json_content

        self.assertEqual(parse_json_content('{"a": 1}'), {"a": 1})
        self.assertEqual(parse_json_content('```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(
            parse_json_content('<think>推理…</think>\n{"a": 1}'), {"a": 1})
        # prose 包裹的 JSON：抽取第一個 { 到最後一個 }
        self.assertEqual(
            parse_json_content('好的，以下是結果：\n{"items": [{"x": 2}]}\n以上。'),
            {"items": [{"x": 2}]})

    def test_unterminated_think_gives_clear_error(self) -> None:
        from GalTransl.AIAssist.providers.openai_compatible import (
            AIAssistTruncatedOutputError,
            parse_json_content,
        )

        with self.assertRaises(AIAssistTruncatedOutputError) as ctx:
            parse_json_content("<think>還在想還在想")
        self.assertIn("maxTokens", str(ctx.exception))
        with self.assertRaises(AIAssistTruncatedOutputError):
            parse_json_content("")

    def test_truncated_think_auto_escalates_max_tokens(self) -> None:
        from types import SimpleNamespace
        from asyncio import run as run_async

        from GalTransl.AIAssist.config import get_provider_options, load_ai_assist_config
        from GalTransl.AIAssist.providers.openai_compatible import (
            OpenAICompatibleProvider,
        )

        config = load_ai_assist_config({"aiAssist": {
            "enabled": True,
            "provider": "openai-compatible",
            "model": "MiniMax-M3",
            "reasoningEffort": "max",
            "providerOptions": {"openai-compatible": {
                "endpoint": "http://127.0.0.1:1/v1",
                "apiKey": "k",
                "maxTokens": 8192,
            }},
        }})
        provider = OpenAICompatibleProvider(config, get_provider_options(config))

        outputs = ["<think>還在想還在想", '<think>想完了</think>{"items": []}']
        calls: list[dict] = []

        async def fake_create(**kwargs):
            calls.append(kwargs)
            content = outputs[len(calls) - 1]
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
            )

        provider._client = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=fake_create))
        )

        result = run_async(provider.generate_json(
            system_prompt="s", user_prompt="u", output_schema={"type": "object"},
        ))
        self.assertEqual(result, {"items": []})
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]["max_tokens"], 8192)
        self.assertEqual(calls[1]["max_tokens"], 32768)

    def test_non_json_markdown_gets_corrective_retry(self) -> None:
        from types import SimpleNamespace
        from asyncio import run as run_async

        from GalTransl.AIAssist.config import get_provider_options, load_ai_assist_config
        from GalTransl.AIAssist.providers.openai_compatible import (
            OpenAICompatibleProvider,
        )

        config = load_ai_assist_config({"aiAssist": {
            "enabled": True,
            "provider": "openai-compatible",
            "model": "MiniMax-M3",
            "reasoningEffort": "max",
            "providerOptions": {"openai-compatible": {
                "endpoint": "http://127.0.0.1:1/v1",
                "apiKey": "k",
            }},
        }})
        provider = OpenAICompatibleProvider(config, get_provider_options(config))

        outputs = [
            "# 角色稱呼關係分析\n\n## 分析說明\n\n本分析基於 corpus……",
            '{"items": [{"speaker": "A"}]}',
        ]
        calls: list[dict] = []

        async def fake_create(**kwargs):
            calls.append(kwargs)
            content = outputs[len(calls) - 1]
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
            )

        provider._client = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=fake_create))
        )

        schema = {"type": "object", "properties": {"items": {"type": "array"}}}
        result = run_async(provider.generate_json(
            system_prompt="s", user_prompt="u", output_schema=schema,
        ))
        self.assertEqual(result, {"items": [{"speaker": "A"}]})
        self.assertEqual(len(calls), 2)
        # system prompt 一律帶純 JSON 指示與 schema 全文
        self.assertIn("JSON Schema", calls[0]["messages"][0]["content"])
        self.assertIn('"items"', calls[0]["messages"][0]["content"])
        # 糾正重試帶原回覆與 schema
        retry_messages = calls[1]["messages"]
        self.assertEqual(retry_messages[2]["role"], "assistant")
        self.assertIn("角色稱呼關係分析", retry_messages[2]["content"])
        self.assertEqual(retry_messages[3]["role"], "user")
        self.assertIn("JSON Schema", retry_messages[3]["content"])
        self.assertIn('"items"', retry_messages[3]["content"])

    def test_non_json_twice_raises(self) -> None:
        from types import SimpleNamespace
        from asyncio import run as run_async

        from GalTransl.AIAssist.config import get_provider_options, load_ai_assist_config
        from GalTransl.AIAssist.providers.openai_compatible import (
            AIAssistNonJsonOutputError,
            OpenAICompatibleProvider,
        )

        config = load_ai_assist_config({"aiAssist": {
            "enabled": True,
            "provider": "openai-compatible",
            "model": "m",
            "reasoningEffort": "max",
            "providerOptions": {"openai-compatible": {
                "endpoint": "http://127.0.0.1:1/v1",
                "apiKey": "k",
            }},
        }})
        provider = OpenAICompatibleProvider(config, get_provider_options(config))
        calls: list[dict] = []

        async def fake_create(**kwargs):
            calls.append(kwargs)
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content="純散文回答"))]
            )

        provider._client = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=fake_create))
        )

        with self.assertRaises(AIAssistNonJsonOutputError):
            run_async(provider.generate_json(
                system_prompt="s", user_prompt="u", output_schema={"type": "object"},
            ))
        self.assertEqual(len(calls), 2)

    def test_truncation_at_ceiling_raises(self) -> None:
        from types import SimpleNamespace
        from asyncio import run as run_async

        from GalTransl.AIAssist.config import get_provider_options, load_ai_assist_config
        from GalTransl.AIAssist.providers.openai_compatible import (
            AIAssistTruncatedOutputError,
            OpenAICompatibleProvider,
        )

        config = load_ai_assist_config({"aiAssist": {
            "enabled": True,
            "provider": "openai-compatible",
            "model": "m",
            "reasoningEffort": "max",
            "providerOptions": {"openai-compatible": {
                "endpoint": "http://127.0.0.1:1/v1",
                "apiKey": "k",
                "maxTokens": 65536,
            }},
        }})
        provider = OpenAICompatibleProvider(config, get_provider_options(config))
        calls: list[dict] = []

        async def fake_create(**kwargs):
            calls.append(kwargs)
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content="<think>沒完"))]
            )

        provider._client = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=fake_create))
        )

        with self.assertRaises(AIAssistTruncatedOutputError):
            run_async(provider.generate_json(
                system_prompt="s", user_prompt="u", output_schema={"type": "object"},
            ))
        self.assertEqual(len(calls), 1)

    def test_non_json_rejected(self) -> None:
        from GalTransl.AIAssist.config import AIAssistProviderError
        from GalTransl.AIAssist.providers.openai_compatible import parse_json_content

        with self.assertRaises(AIAssistProviderError):
            parse_json_content("完全沒有 JSON 的回答")


class ResultShapeCoercionTests(unittest.TestCase):
    def test_analysis_candidate_coercion(self) -> None:
        from GalTransl.AIAssist.project_analysis import _coerce_candidate_items

        items = [{"speaker": "A", "addressee": "B"}]
        # 標準形
        self.assertEqual(_coerce_candidate_items({"items": items}), items)
        # 單一候選物件（帶 evidence）
        single = {"speaker": "A", "evidence": [{"filename": "f", "index": 1}]}
        self.assertEqual(_coerce_candidate_items(single), [single])
        # 自創 key 包 items
        self.assertEqual(_coerce_candidate_items({"addresses": items}), items)
        self.assertEqual(
            _coerce_candidate_items({"analysis": "說明文字", "relations": items}),
            items,
        )
        # 兩個 dict 列表時無法判斷，不亂猜
        self.assertEqual(
            _coerce_candidate_items({"a": items, "b": [{"x": 1}]}), [])
        # 空與非 dict
        self.assertEqual(_coerce_candidate_items({"items": []}), [])
        self.assertEqual(_coerce_candidate_items(None), [])
        self.assertEqual(_coerce_candidate_items([1, 2]), [])

    def test_coerce_variants(self) -> None:
        from GalTransl.AIAssist.service import _coerce_result_items

        std = {"items": [{"selection_id": 0, "action": "keep"}]}
        self.assertEqual(_coerce_result_items(std), std["items"])
        single = {"selection_id": 0, "suggested_text": "X"}
        self.assertEqual(_coerce_result_items(single), [single])
        wrapped = {"replace": {"selection_id": 0, "suggested_text": "X"}}
        out = _coerce_result_items(wrapped)
        self.assertEqual(out[0]["action"], "replace")
        self.assertEqual(out[0]["suggested_text"], "X")
        listed = {"keep": [{"selection_id": 0}, {"selection_id": 1}]}
        out = _coerce_result_items(listed)
        self.assertEqual([i["selection_id"] for i in out], [0, 1])
        self.assertTrue(all(i["action"] == "keep" for i in out))
        self.assertEqual(_coerce_result_items({"note": "無關"}), [])
        self.assertEqual(_coerce_result_items("gibberish"), [])


class RestrictedLexiconUnificationTests(unittest.TestCase):
    def test_analysis_restricted_covers_scan_lexicon(self) -> None:
        from GalTransl.AIAssist.project_analysis import _restricted_regex

        rx = _restricted_regex({"restrictedPatterns": []})
        # 掃描詞表的明確詞與擬聲詞都必須被預分析的政策 B 攔下
        for text in ("オマンコという言葉", "ぬぷぬぷと音がした", "セックスの話", "おちんちんの話題"):
            self.assertIsNotNone(rx.search(text), text)
        self.assertIsNone(rx.search("おはようございます"))


class FakeAnalysisProvider:
    """分批測試用假 provider：記錄呼叫數，每批回一個以批內容區分的候選。"""

    calls = 0

    def __init__(self, config, options) -> None:
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None

    async def status(self):
        return {"available": True}

    async def generate_json(self, *, system_prompt, user_prompt, output_schema):
        import json

        FakeAnalysisProvider.calls += 1
        payload = json.loads(user_prompt)
        first = payload["lines"][0]["index"] if payload["lines"] else 0
        return {"items": [{
            "speaker": "凜", "addressee": "拓也", "allowed": [f"拓也{first}號"],
            "confidence": 0.9, "reason": "test",
            "evidence": [{"filename": payload["lines"][0]["filename"], "index": first, "text": "x"}],
        }]}


class AnalysisBatchingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.project_dir = self.tmp.name
        os.makedirs(os.path.join(self.project_dir, "gt_input"), exist_ok=True)
        self.config = project_config()
        self.config["aiAssist"]["provider"] = "fake-analysis"
        self.config["aiAssist"]["analysis"] = {
            "maxLines": 30, "maxChars": 80000, "maxItems": 20,
            "evidencePerItem": 2, "allowRestricted": False,
            "restrictedPatterns": [], "batchLines": 10,
        }
        with open(os.path.join(self.project_dir, "config.yaml"), "w", encoding="utf-8") as stream:
            safe_dump(self.config, stream, allow_unicode=True, sort_keys=False)
        rows = [{"index": i, "name": "凜", "message": f"セリフその{i}です、拓也。"} for i in range(1, 25)]
        with open(os.path.join(self.project_dir, "gt_input", "scene.json"), "wb") as stream:
            stream.write(orjson.dumps(rows))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_analysis_batches_and_dedupes(self) -> None:
        import asyncio
        from GalTransl.AIAssist.providers.base import register_provider
        from GalTransl.AIAssist.project_analysis import ProjectAnalysisService

        register_provider("fake-analysis", FakeAnalysisProvider)
        FakeAnalysisProvider.calls = 0
        service = ProjectAnalysisService(self.project_dir, self.config, "config.yaml")
        draft = asyncio.run(service.generate("address"))
        # 24 行、batchLines 10 → 3 批；每批一個相異候選 → 3 項草稿
        self.assertEqual(FakeAnalysisProvider.calls, 3)
        self.assertEqual(len(draft["items"]), 3)
        # 同 value 跨批重複時要去重：再跑一次，回傳固定 value
        async def same(**kw):
            return {"items": [{
                "speaker": "凜", "addressee": "拓也", "allowed": ["拓也"],
                "confidence": 0.9, "reason": "t",
                "evidence": [{"filename": "scene.json", "index": 1, "text": "x"}]}]}
        FakeAnalysisProvider.generate_json = staticmethod(lambda **kw: same(**kw))
        draft2 = asyncio.run(service.generate("address"))
        self.assertEqual(len(draft2["items"]), 1)


class FakeEnrichProvider:
    def __init__(self, config, options) -> None:
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None

    async def status(self):
        return {"available": True}

    async def generate_json(self, *, system_prompt, user_prompt, output_schema):
        import json as _json

        items = []
        for line in user_prompt.splitlines():
            if line.startswith("候選詞："):
                term = line[len("候選詞："):].split("（")[0].strip()
                if term == "ダメ詞":
                    items.append({"term": term, "target": "", "note": ""})  # 無法判斷 → 跳過
                else:
                    items.append({"term": term, "target": f"譯{term}", "note": "測試詞"})
        return {"items": items}


class TermEnrichTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.project_dir = self.tmp.name
        os.makedirs(os.path.join(self.project_dir, "gt_input"), exist_ok=True)
        self.config = project_config()
        self.config["aiAssist"]["provider"] = "fake-enrich"
        with open(os.path.join(self.project_dir, "config.yaml"), "w", encoding="utf-8") as stream:
            safe_dump(self.config, stream, allow_unicode=True, sort_keys=False)
        with open(os.path.join(self.project_dir, "gt_input", "scene.json"), "wb") as stream:
            stream.write(orjson.dumps([
                {"index": 1, "name": "凜", "message": "ぬぷぬぷと音がした"},
                {"index": 2, "name": "凜", "message": "聖ミルフィーユ学園へ"},
                {"index": 3, "message": "ダメ詞がある"},
            ]))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_enrich_writes_dictionary_and_wires_config(self) -> None:
        import time
        from GalTransl.AIAssist.providers.base import register_provider
        from GalTransl.AIAssist.scan import TermEnrichManager

        register_provider("fake-enrich", FakeEnrichProvider)
        manager = TermEnrichManager()
        manager.start(self.project_dir, self.config, "config.yaml", [
            {"term": "ぬぷぬぷ"},
            {"term": "聖ミルフィーユ学園", "type": "location"},
            {"term": "ダメ詞"},
            {"term": "幻覺詞不在原文"},  # 沒例句仍會送出，由假 provider 回傳處置
        ])
        for _ in range(100):
            status = manager.status(self.project_dir)
            if status["status"] in {"completed", "failed", "stopped"}:
                break
            time.sleep(0.05)
        self.assertEqual(status["status"], "completed")
        added = {item["term"]: item for item in status["added_terms"]}
        self.assertIn("ぬぷぬぷ", added)
        self.assertEqual(added["ぬぷぬぷ"]["target"], "譯ぬぷぬぷ")
        self.assertIn("ダメ詞", status["skipped_terms"])  # target 空 → 跳過

        dict_path = os.path.join(self.project_dir, "AI_Assist_專案GPT字典.txt")
        self.assertTrue(os.path.isfile(dict_path))
        content = open(dict_path, encoding="utf-8").read()
        self.assertIn("ぬぷぬぷ\t譯ぬぷぬぷ\t測試詞", content)
        self.assertNotIn("ダメ詞", content)
        with open(os.path.join(self.project_dir, "config.yaml"), encoding="utf-8") as stream:
            saved = safe_load(stream)
        self.assertIn("(project_dir)AI_Assist_專案GPT字典.txt", saved["dictionary"]["gpt.dict"])


class FakeRefineProvider:
    def __init__(self, config, options) -> None:
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None

    async def status(self):
        return {"available": True}

    async def generate_json(self, *, system_prompt, user_prompt, output_schema):
        items = []
        for line in user_prompt.splitlines():
            if line.startswith("詞條："):
                term = line[len("詞條："):].split("\t")[0].strip()
                item = {"term": term, "note": f"精修備註-{term}"}
                if "target" in str(output_schema):
                    item["target"] = f"新譯{term}"
                items.append(item)
        return {"items": items}


class DictRefineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.project_dir = self.tmp.name
        os.makedirs(os.path.join(self.project_dir, "gt_input"), exist_ok=True)
        self.config = project_config()
        self.config["aiAssist"]["provider"] = "fake-refine"
        self.config["dictionary"]["gpt.dict"] = ["GPT字典.txt", "(project_dir)项目GPT字典.txt"]
        with open(os.path.join(self.project_dir, "config.yaml"), "w", encoding="utf-8") as stream:
            safe_dump(self.config, stream, allow_unicode=True, sort_keys=False)
        with open(os.path.join(self.project_dir, "gt_input", "scene.json"), "wb") as stream:
            stream.write(orjson.dumps([{"index": 1, "name": "凜", "message": "ぬぷぬぷと音がした"}]))
        with open(os.path.join(self.project_dir, "项目GPT字典.txt"), "w", encoding="utf-8") as stream:
            stream.write("// 註解行保留\nぬぷぬぷ\t咕噗咕噗\t舊備註\n保留詞\t保留譯\t保留備註\n")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _run(self, manager, **kwargs):
        import time
        manager.start(self.project_dir, self.config, "config.yaml", "(project_dir)项目GPT字典.txt", **kwargs)
        for _ in range(100):
            status = manager.status(self.project_dir)
            if status["status"] in {"completed", "failed", "stopped"}:
                return status
            time.sleep(0.05)
        raise AssertionError("refine did not finish")

    def test_refine_note_only_and_sources_filter(self) -> None:
        from GalTransl.AIAssist.providers.base import register_provider
        from GalTransl.AIAssist.scan import DictRefineManager

        register_provider("fake-refine", FakeRefineProvider)
        status = self._run(DictRefineManager(), sources=["ぬぷぬぷ"], fields=["note"])
        self.assertEqual(status["status"], "completed")
        content = open(os.path.join(self.project_dir, "项目GPT字典.txt"), encoding="utf-8").read()
        self.assertIn("// 註解行保留", content)
        self.assertIn("ぬぷぬぷ\t咕噗咕噗\t精修備註-ぬぷぬぷ", content)  # dst 不動、備註更新
        self.assertIn("保留詞\t保留譯\t保留備註", content)  # sources 過濾：未選詞不動

    def test_refine_target_and_note(self) -> None:
        from GalTransl.AIAssist.providers.base import register_provider
        from GalTransl.AIAssist.scan import DictRefineManager

        register_provider("fake-refine", FakeRefineProvider)
        status = self._run(DictRefineManager(), fields=["target", "note"])
        self.assertEqual(status["status"], "completed")
        content = open(os.path.join(self.project_dir, "项目GPT字典.txt"), encoding="utf-8").read()
        self.assertIn("ぬぷぬぷ\t新譯ぬぷぬぷ\t精修備註-ぬぷぬぷ", content)

    def test_unconfigured_file_rejected(self) -> None:
        from GalTransl.AIAssist.scan import DictRefineManager

        with self.assertRaises(AIAssistConfigurationError):
            DictRefineManager().start(
                self.project_dir, self.config, "config.yaml", "../../etc/passwd")
        with self.assertRaises(AIAssistConfigurationError):
            DictRefineManager().start(
                self.project_dir, self.config, "config.yaml", "沒掛載的字典.txt")
