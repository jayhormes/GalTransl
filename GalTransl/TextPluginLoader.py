from __future__ import annotations

import os
from copy import deepcopy
from pathlib import Path

from GalTransl import LOGGER
from GalTransl.ConfigHelper import CProjectConfig
from GalTransl.GTPlugin import GTextPlugin
from GalTransl.yapsy.PluginManager import PluginManager


def _global_plugin_root() -> str:
    # PyInstaller 打包版的 __file__ 指向 bundle 內部，必須用統一解析
    from GalTransl.Utils import resolve_plugin_root

    return resolve_plugin_root()


def _plugin_info_path(project_dir: str, configured_name: str) -> str:
    if "(project_dir)" in configured_name:
        name = configured_name.replace("(project_dir)", "", 1)
        return os.path.join(project_dir, "plugins", name, f"{name}.yaml")
    return os.path.join(_global_plugin_root(), configured_name, f"{configured_name}.yaml")


def load_text_plugins(project_config: CProjectConfig):
    """Load configured text plugins for a non-translation refresh pass.

    The returned plugin infos can be passed directly to
    ``preprocess_trans_list`` and ``postprocess_trans_list``. Callers must not
    invoke ``gtp_final``: final hooks may send notifications or write whole-run
    reports and are inappropriate for a cache-editor refresh.
    """

    project_dir = project_config.getProjectDir()
    configured = project_config.getTextPluginList() or []
    if not isinstance(configured, list) or not configured:
        return []

    manager = PluginManager(
        {"GTextPlugin": GTextPlugin},
        [_global_plugin_root(), os.path.join(project_dir, "plugins")],
    )
    manager.locatePlugins()
    candidates = []
    for configured_name in configured:
        name = str(configured_name).strip()
        if not name:
            continue
        candidate = manager.getPluginCandidateByInfoPath(
            _plugin_info_path(project_dir, name)
        )
        if candidate is None:
            LOGGER.warning(f"刷新問題時找不到文本插件：{name}，已略過")
            continue
        candidates.append(candidate)
    manager.setPluginCandidates(candidates)
    manager.loadPlugins()

    project_plugin_config = project_config.getPluginConfigSection()
    common_config = deepcopy(project_config.getCommonConfigSection())
    common_config["project_dir"] = project_dir
    loaded = []
    for plugin in manager.getPluginsOfCategory("GTextPlugin"):
        plugin_config = deepcopy(plugin.yaml_dict)
        module_name = str(plugin_config.get("Core", {}).get("Module", ""))
        overrides = project_plugin_config.get(module_name, {})
        if isinstance(overrides, dict):
            plugin_config.setdefault("Settings", {}).update(overrides)
        try:
            plugin.plugin_object.gtp_init(plugin_config, common_config)
        except Exception as exc:
            LOGGER.error(f"刷新問題時文本插件 {plugin.name} 載入失敗：{exc}")
            continue
        loaded.append(plugin)
    return loaded
