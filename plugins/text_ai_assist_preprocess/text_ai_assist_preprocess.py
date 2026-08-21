from __future__ import annotations

import os

import orjson

from GalTransl import CACHE_FOLDERNAME, LOGGER
from GalTransl.AIAssist.service import (
    AI_ASSIST_CACHE_DIR,
    PREPROCESS_OVERRIDES_FILE,
    preprocess_key,
)
from GalTransl.CSentense import CSentense
from GalTransl.GTPlugin import GTextPlugin


class AIAssistPreprocess(GTextPlugin):
    """Apply pre-approved AI source overrides without making network calls."""

    def gtp_init(self, plugin_conf: dict, project_conf: dict):
        self.overrides: dict = {}
        project_dir = str(project_conf.get("project_dir", ""))
        override_path = os.path.join(
            project_dir,
            CACHE_FOLDERNAME,
            AI_ASSIST_CACHE_DIR,
            PREPROCESS_OVERRIDES_FILE,
        )
        if not os.path.isfile(override_path):
            LOGGER.info("[AI Assist] 尚無已核准的譯前 override")
            return
        try:
            with open(override_path, "rb") as stream:
                data = orjson.loads(stream.read())
            overrides = data.get("overrides", {}) if isinstance(data, dict) else {}
            if isinstance(overrides, dict):
                self.overrides = overrides
            LOGGER.info(f"[AI Assist] 已載入 {len(self.overrides)} 筆譯前 override")
        except Exception as exc:
            LOGGER.warning(f"[AI Assist] 無法載入譯前 override: {exc}")

    def after_src_processed(self, tran: CSentense) -> CSentense:
        key = preprocess_key(tran.pre_src, tran.speaker)
        override = self.overrides.get(key)
        if not isinstance(override, dict):
            return tran
        if str(override.get("pre_src", "")) != tran.pre_src:
            return tran
        if override.get("speaker", "") != tran.speaker:
            return tran
        replacement = override.get("post_src_override")
        if isinstance(replacement, str) and replacement:
            tran.post_src = replacement
        return tran
