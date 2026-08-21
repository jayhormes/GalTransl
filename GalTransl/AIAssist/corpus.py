from __future__ import annotations

import hashlib
import json
import os
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from GalTransl.ConfigHelper import CProjectConfig
from GalTransl.GTPlugin import GFilePlugin
from GalTransl.Utils import get_file_list
from GalTransl.yapsy.PluginManager import PluginManager

from GalTransl.AIAssist.config import AIAssistConfigurationError


@dataclass(frozen=True)
class CorpusLine:
    filename: str
    index: int
    speaker: str | list[str]
    text: str

    def public(self) -> dict[str, Any]:
        return {
            "filename": self.filename,
            "index": self.index,
            "speaker": self.speaker,
            "text": self.text,
        }


@dataclass(frozen=True)
class ProjectCorpus:
    lines: list[CorpusLine]
    source_hash: str
    files: list[str]
    speaker_counts: dict[str, int]
    errors: list[dict[str, str]]


def _plugin_root() -> str:
    # PyInstaller 打包版的 __file__ 指向 bundle 內部，必須用統一解析
    from GalTransl.Utils import resolve_plugin_root

    return resolve_plugin_root()


def _speaker_value(value: Any) -> str | list[str]:
    if isinstance(value, list):
        return [str(item) for item in value if str(item).strip()]
    return str(value or "")


def _speaker_names(value: str | list[str]) -> list[str]:
    return value if isinstance(value, list) else ([value] if value else [])


def _load_file_plugin(config: CProjectConfig):
    plugin_name = config.getFilePlugin()
    if not plugin_name:
        raise AIAssistConfigurationError("project filePlugin is not configured")
    manager = PluginManager(
        {"GFilePlugin": GFilePlugin},
        [_plugin_root(), os.path.join(config.getProjectDir(), "plugins")],
    )
    manager.locatePlugins()
    if "(project_dir)" in plugin_name:
        clean_name = plugin_name.replace("(project_dir)", "")
        info_path = os.path.join(
            config.getProjectDir(), "plugins", clean_name, f"{clean_name}.yaml"
        )
    else:
        clean_name = plugin_name
        info_path = os.path.join(_plugin_root(), clean_name, f"{clean_name}.yaml")
    candidate = manager.getPluginCandidateByInfoPath(info_path)
    if candidate is None:
        raise AIAssistConfigurationError(
            f"AI Assist could not locate file plugin: {plugin_name}"
        )
    manager.setPluginCandidates([candidate])
    manager.loadPlugins()
    plugins = manager.getPluginsOfCategory("GFilePlugin")
    if not plugins:
        raise AIAssistConfigurationError(
            f"AI Assist could not load file plugin: {plugin_name}"
        )
    plugin = plugins[0]
    plugin_conf = deepcopy(plugin.yaml_dict)
    plugin_settings = config.getPluginConfigSection().get(clean_name, {})
    if isinstance(plugin_settings, dict):
        plugin_conf.setdefault("Settings", {}).update(plugin_settings)
    common = deepcopy(config.getCommonConfigSection())
    common["project_dir"] = config.getProjectDir()
    plugin.plugin_object.gtp_init(plugin_conf, common)
    return plugin.plugin_object


def load_project_corpus(
    project_dir: str,
    config_name: str = "config.yaml",
) -> ProjectCorpus:
    config = CProjectConfig(project_dir, config_name)
    input_dir = config.getInputPath()
    if not os.path.isdir(input_dir):
        raise AIAssistConfigurationError(f"input directory not found: {input_dir}")
    plugin = _load_file_plugin(config)
    lines: list[CorpusLine] = []
    errors: list[dict[str, str]] = []
    try:
        for file_path in sorted(get_file_list(input_dir)):
            filename = os.path.relpath(file_path, input_dir).replace(os.sep, "/")
            try:
                entries = plugin.load_file(file_path)
            except Exception as exc:
                errors.append({"filename": filename, "error": str(exc)})
                continue
            if not isinstance(entries, list):
                errors.append({"filename": filename, "error": "file plugin did not return a list"})
                continue
            for position, entry in enumerate(entries, start=1):
                if not isinstance(entry, dict):
                    continue
                text = str(
                    entry.get("message", "")
                    or entry.get("pre_src", "")
                    or entry.get("pre_jp", "")
                )
                if not text.strip():
                    continue
                try:
                    index = int(entry.get("index", position))
                except (TypeError, ValueError):
                    index = position
                speaker = _speaker_value(entry.get("name", entry.get("names", "")))
                lines.append(CorpusLine(filename, index, speaker, text))
    finally:
        try:
            plugin.gtp_final()
        except Exception:
            pass

    if not lines:
        detail = f"; loader errors: {errors}" if errors else ""
        raise AIAssistConfigurationError(
            f"AI Assist found no source lines in {input_dir}{detail}"
        )
    payload = [line.public() for line in lines]
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    speaker_counts: dict[str, int] = {}
    for line in lines:
        for name in _speaker_names(line.speaker):
            speaker_counts[name] = speaker_counts.get(name, 0) + 1
    return ProjectCorpus(
        lines=lines,
        source_hash=hashlib.sha256(encoded).hexdigest(),
        files=sorted({line.filename for line in lines}),
        speaker_counts=dict(
            sorted(speaker_counts.items(), key=lambda item: (-item[1], item[0]))
        ),
        errors=errors,
    )
