from __future__ import annotations

import os
import sys
import tempfile
import unittest

import orjson
from yaml import safe_dump, safe_load

from GalTransl.AIAssist.service import AIAssistService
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
        self.config = project_config()
        with open(os.path.join(self.project_dir, "config.yaml"), "w", encoding="utf-8") as stream:
            safe_dump(self.config, stream, allow_unicode=True, sort_keys=False)
        self.cache_path = os.path.join(self.project_dir, "transl_cache", "scene.json")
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


if __name__ == "__main__":
    unittest.main()
