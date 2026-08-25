# -*- coding: utf-8 -*-
"""Inline-speaker file plugin for GalTransl（泛用版）.

適用：說話者內嵌在 message 行首的腳本格式，例如：

    {"index": 4, "message": "琴音「今日はいい天気ね」"}

load_file 時做可逆拆分：
    {"index": 4, "name": "琴音", "message": "「今日はいい天気ね」"}
讓 GalTransl 內部以標準 speaker 流程運作（Sakura 後端包裝、視角表、稱呼表、
name替換表、AI Assist 語料統計全部生效）；save_file 時把標籤接回行首還原。

原始 gt_input 一律不改動；拆分只在記憶體中發生，完全可逆。

拆分規則（泛用，各遊戲透過 Settings 微調）：
- 行首「短標籤 + 開引號」才視為內嵌說話者
- 標籤長度上限 max_label_len（預設 8）
- 全假名標籤預設不拆（旁白接續詞如 なお『…』），allow_kana_names 白名單除外
- narrative_prefixes 旁白前綴詞不拆（これから先は『…』等）
- mixed_quote_labels 允許混用引號『…」的群組/路人標籤
- 多人分隔符（・／/）→ names 陣列，輸出以 multi_name_sep 接回
- 不平衡引號照樣拆 speaker，交給 GalTransl analyse_dialogue() 跨行配對

引號對可自訂 quote_pairs，例如日文「」『』之外還支援 “” ‘’ 等。
"""

import json
import os
import re

from GalTransl import LOGGER
from GalTransl.GTPlugin import GFilePlugin


class file_plugin(GFilePlugin):
    def gtp_init(self, plugin_conf: dict, project_conf: dict):
        self.pname = plugin_conf["Core"].get("Name", "")
        settings = plugin_conf.get("Settings") or {}

        # 標籤長度上限
        self.max_label_len = int(settings.get("max_label_len", 8))
        # 全假名角色名白名單
        self.kana_allow = set(settings.get("allow_kana_names") or [])
        # 旁白前綴詞（這些開頭的標籤視為旁白）
        self.narrative_prefixes = tuple(
            settings.get("narrative_prefixes")
            or (
                "これ", "それ", "その", "この", "なお", "また", "さらに",
                "ただし", "ちなみに",
            )
        )
        # 允許混用引號的群組標籤
        self.mixed_quote_labels = set(settings.get("mixed_quote_labels") or [])
        # 多人分隔符（正則字元類內容）
        sep_chars = settings.get("multi_name_seps") or "・/／"
        self._name_sep_re = re.compile("[" + re.escape(sep_chars) + "]")
        self.multi_join = settings.get("multi_join") or "・"
        # 引號對：(opener, closer) 清單；第一組是主要對（決定 closer 判斷）
        pairs = settings.get("quote_pairs") or [["「", "」"], ["『", "』"]]
        openers = "".join(re.escape(p[0]) for p in pairs)
        self._quote_pairs = {p[0]: p[1] for p in pairs}
        # 標籤 = 行首到第一個開引號之間的文字
        self._label_re = re.compile(rf"^([^「『“\"'\r\n]+?)([{openers}])(.*)$", re.S)
        # 標籤內不可出現的字元
        forbid = settings.get("label_forbid_chars")
        self._label_forbid = forbid if forbid is not None else "。、，！？!?：:（）()"

        self._stats = {"split": 0, "names": 0, "passthrough": 0}
        # basename -> [每行還原資訊]（load 用 input 路徑、save 用 output 路徑，僅檔名相同）
        self._layout = {}

    # ---------- 拆分邏輯 ----------

    def _try_split(self, text: str):
        """嘗試把 'label「message」' 拆成 (names, body, opener)。

        回傳 None 表示不是內嵌說話者行。
        """
        m = self._label_re.match(text)
        if not m:
            return None
        label, opener, rest = m.group(1), m.group(2), m.group(3)
        closer = self._quote_pairs[opener]
        if not label or len(label) > self.max_label_len:
            return None
        if any(c in self._label_forbid for c in label):
            return None
        # 全假名標籤預設不拆（旁白接續詞），白名單除外
        if re.fullmatch(r"[ぁ-んァ-ヶーー]+", label) and label not in self.kana_allow:
            return None
        if label.startswith(self.narrative_prefixes):
            return None

        names = [x for x in self._name_sep_re.split(label) if x]
        if not names:
            return None  # 標籤本身就是分隔符（如章節標題『…』），不拆

        n_open = text.count(opener)
        n_close = text.count(closer)

        # 標準對話（含巢狀「「「）：message 保留 label 後完整原文；
        # analyse_dialogure 吃進 left/right_symbol，recover 原樣加回 → 完全可逆
        if n_open >= 1 and n_open == n_close:
            return names, text[len(label):], opener

        # 混用引號（如 『…」）：mixed_quote_labels 白名單才拆
        if opener == "『" and n_close > 0 and label in self.mixed_quote_labels:
            return names, text[len(label):], opener

        # 不平衡（跨行對話/漏引號）：照樣拆 speaker，
        # analyse_dialogue 情況2/3 會把後續行併入同段對話並補齊符號
        return names, text[len(label):], opener

    # ---------- GFilePlugin 介面 ----------

    def load_file(self, file_path: str) -> list:
        if not file_path.endswith(".json"):
            raise TypeError("请检查filePlugin的配置并选择合适的文件插件.")
        with open(file_path, "r", encoding="utf-8") as f:
            json_list = json.loads(f.read())

        layout = []
        out = []
        for item in json_list:
            msg = item.get("message", "")
            new_item = dict(item)
            split = self._try_split(msg) if isinstance(msg, str) else None
            if split is None:
                layout.append(None)
                self._stats["passthrough"] += 1
            else:
                names, body, _opener = split
                new_item.pop("name", None)
                new_item.pop("names", None)
                if len(names) > 1:
                    new_item["names"] = names
                    self._stats["names"] += 1
                else:
                    new_item["name"] = names[0]
                    self._stats["split"] += 1
                new_item["message"] = body
                layout.append({
                    "label": self.multi_join.join(names),
                    "multi": len(names) > 1,
                })
            out.append(new_item)

        key = os.path.basename(file_path)
        self._layout[key] = layout
        LOGGER.info(
            f"[{self.pname}] {os.path.basename(file_path)}: "
            f"拆分 {self._stats['split'] + self._stats['names']} / "
            f"保留 {self._stats['passthrough']}"
        )
        return out

    def save_file(self, file_path: str, transl_json: list):
        key = os.path.basename(file_path)
        layout = self._layout.get(key)
        result = []
        for i, item in enumerate(transl_json):
            new_item = dict(item)
            info = layout[i] if layout and i < len(layout) else None
            if info is not None:
                # recover_dialogue_symbol 已把引號還原在 message 內；只需接回標籤
                if info["multi"]:
                    nm = item.get("names") or []
                    name = self.multi_join.join(str(x) for x in nm) if nm else info["label"]
                    new_item.pop("names", None)
                else:
                    name = str(item.get("name")) if item.get("name") else info["label"]
                    new_item.pop("name", None)
                new_item["message"] = name + new_item.get("message", "")
            result.append(new_item)

        with open(file_path, "wb") as f:
            f.write(json.dumps(result, ensure_ascii=False, indent=2).encode("utf-8"))

    def gtp_final(self):
        LOGGER.info(
            f"[{self.pname}] 總計：單人拆分 {self._stats['split']}、"
            f"多人拆分 {self._stats['names']}、未拆 {self._stats['passthrough']}"
        )
