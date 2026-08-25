# -*- coding: utf-8 -*-
"""Inline-speaker file plugin for GalTransl（泛用版）.

適用：說話者內嵌在 message 行首的腳本格式，例如：

    {"index": 4, "message": "琴音「今日はいい天気ね」"}

load_file 時做可逆拆分：
    {"index": 4, "name": "琴音", "message": "「今日はいい天気ね」"}
讓 GalTransl 內部以標準 speaker 流程運作（Sakura 後端包裝、視角表、稱呼表、
name替換表、AI Assist 語料統計全部生效）；save_file 時把標籤接回行首還原。

原始 gt_input 一律不改動；拆分只在記憶體中發生，完全可逆。

⚠ 依賴 LLMTranslate.preprocess_trans_list 的 analyse_dialogue 白名單包含
"file_inline_speaker"——沒有它，引號會留在 post_src，Sakura 後端對有 speaker
的行再包一層 name「…」變成雙重引號，解析時剝引號會把譯文引號吃掉。

拆分規則（泛用，各遊戲透過 Settings 微調）：
- 行首「短標籤 + 開引號」才視為內嵌說話者
- deny_labels 精確比對黑名單，最優先（掃語料抓到的旁白誤拆逐條登記）
- 標籤長度上限 max_label_len（預設 8）
- 全假名標籤預設不拆（旁白接續詞如 なお『…』），allow_kana_names 白名單除外
- narrative_prefixes 旁白前綴詞不拆（これから先は『…』等）
- 多人分隔符（・／/）→ names 陣列，輸出以 multi_name_sep 接回
- 不平衡／混用引號（跨行對話、『…」）照樣拆 speaker，
  交給 GalTransl analyse_dialogue() 跨行配對；label 過濾器負責擋旁白

引號對可自訂 quote_pairs，例如日文「」『』之外還支援 “” ‘’ 等。
"""

import json
import os
import re
import threading

from GalTransl import LOGGER
from GalTransl.GTPlugin import GFilePlugin


class file_plugin(GFilePlugin):
    def gtp_init(self, plugin_conf: dict, project_conf: dict):
        self.pname = plugin_conf["Core"].get("Name", "")
        settings = plugin_conf.get("Settings") or {}

        # 標籤長度上限
        self.max_label_len = int(settings.get("max_label_len", 8))
        # 精確比對黑名單（掃語料抓到的旁白誤拆，逐條登記）
        self.deny_labels = set(settings.get("deny_labels") or [])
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
        # 多人分隔符（正則字元類內容）
        sep_chars = settings.get("multi_name_seps") or "・/／"
        self._name_sep_re = re.compile("[" + re.escape(sep_chars) + "]")
        self.multi_join = settings.get("multi_join") or "・"
        # 引號對：(opener, closer) 清單
        pairs = settings.get("quote_pairs") or [["「", "」"], ["『", "』"]]
        openers = "".join(re.escape(p[0]) for p in pairs)
        self._quote_pairs = {p[0]: p[1] for p in pairs}
        # 標籤 = 行首到第一個開引號之間的文字；排除集由設定的 openers 動態組成，
        # 再加直引號（標籤不該含引號）與換行
        self._label_re = re.compile(
            rf"^([^{openers}“\"'\r\n]+?)([{openers}])(.*)$", re.S
        )
        # 標籤內不可出現的字元
        forbid = settings.get("label_forbid_chars")
        self._label_forbid = forbid if forbid is not None else "。、，！？!?：:（）()"

        self._stats = {"split": 0, "names": 0, "passthrough": 0}
        self._stats_lock = threading.Lock()  # load_file 由執行緒池並發呼叫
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
        label, opener = m.group(1), m.group(2)
        if not label or label in self.deny_labels:
            return None
        if len(label) > self.max_label_len:
            return None
        if any(c in self._label_forbid for c in label):
            return None
        # 全假名標籤預設不拆（旁白接續詞），白名單除外
        if re.fullmatch(r"[ぁ-んァ-ヶー]+", label) and label not in self.kana_allow:
            return None
        if label.startswith(self.narrative_prefixes):
            return None

        names = [x for x in self._name_sep_re.split(label) if x]
        if not names:
            return None  # 標籤本身就是分隔符（如章節標題 ・『…』），不拆

        # message 保留 label 後完整原文（含引號）；平衡引號由 analyse_dialogue
        # 吃進 left/right_symbol 後 recover 原樣加回，不平衡引號（跨行對話）由
        # 其情況2/3 跨行配對 → 全部可逆
        return names, text[len(label):], opener

    # ---------- GFilePlugin 介面 ----------

    def load_file(self, file_path: str) -> list:
        if not file_path.endswith(".json"):
            raise TypeError("请检查filePlugin的配置并选择合适的文件插件.")
        with open(file_path, "r", encoding="utf-8") as f:
            json_list = json.loads(f.read())

        layout = []
        out = []
        n_split = n_names = n_pass = 0
        for item in json_list:
            msg = item.get("message", "")
            new_item = dict(item)
            split = self._try_split(msg) if isinstance(msg, str) else None
            if split is None:
                layout.append(None)
                n_pass += 1
            else:
                names, body, _opener = split
                new_item.pop("name", None)
                new_item.pop("names", None)
                if len(names) > 1:
                    new_item["names"] = names
                    n_names += 1
                else:
                    new_item["name"] = names[0]
                    n_split += 1
                new_item["message"] = body
                layout.append({
                    "label": self.multi_join.join(names),
                    "multi": len(names) > 1,
                })
            out.append(new_item)

        key = os.path.basename(file_path)
        with self._stats_lock:
            if key in self._layout:
                LOGGER.warning(
                    f"[{self.pname}] 檔名重複：{key} 的還原資訊被覆蓋"
                    f"（多個子目錄有同名檔時輸出會錯亂，請改檔名）"
                )
            self._layout[key] = layout
            self._stats["split"] += n_split
            self._stats["names"] += n_names
            self._stats["passthrough"] += n_pass
        LOGGER.info(
            f"[{self.pname}] {key}: 拆分 {n_split + n_names} / 保留 {n_pass}"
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
