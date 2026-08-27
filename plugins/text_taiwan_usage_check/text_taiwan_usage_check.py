import os
import re

from GalTransl import LOGGER
from GalTransl.CSentense import CSentense
from GalTransl.GTPlugin import GTextPlugin

PROBLEM_TAG = "台灣用語"

# 內建詞表：大陸用語 -> 建議的台灣用語
# 同時收錄簡/繁兩種寫法（非 sakura 引擎的輸出可能混雜簡體字形）
# 只收誤報率低的詞；「程序」「水平」「設置」等在台灣有其他常用義的詞
# 請視專案情況自行加進 yaml 的 extra_words
# OpenCC 假警報字（s2twp 鬆綁異體字可能誤報，但 plugin 機制無法處理 — 說明見下）
#
# 主人 2026-08-27 C 子方案確認：以下這些字在台灣繁體本來就是標準用法，
# plugin **不會主動報警**（因為它們不在 DEFAULT_WORDS 也不在 extra_words），
# 但人工審閱時若看到 OpenCC 把「群」轉成「羣」、把「吃」轉成「喫」這類異體字，
# 會誤以為是 plugin 漏抓。實際上這是 OpenCC STCharacters/TWVariants 異體字鬆綁
# 的副作用，**只在 Stage 1 之前的 OpenCC 階段發生**，到 plugin 時譯文已是「群/吃/唇/床」。
#
# 解法：人類讀 shared file / SOP 知道這是 OpenCC 的「正確處理結果」，不是錯誤。
# plugin **不需要**處理這些字（加進 DEFAULT_WORDS 反而會誤報）。
#
# 受保護字清單（人類記憶）：
#   - STCharacters 異體字鬆綁：群/吃/唇/床/游（OpenCC s2tw/s2twp 保留為標準繁體）
#   - TWVariants 罕用字鬆綁：痴女/痴漢（AV 業界通用詞，保留『痴』）
#   - 時間用語：高峰期/上班高峰期（保留『峰』不改成『巔』）
#   - 本作 AV 譯法定案：秘裂/秘壺/秘部（保留『秘』不改成『祕』）
#
# 若日後 plugin 機制升級支援「已審核明示」功能，可把 OPENCC_FALSE_POSITIVES
# 從註解改為 dict 結構供 plugin 載入。

DEFAULT_WORDS = {
    # 問候語
    "早上好": "早安",
    "中午好": "午安",
    "下午好": "午安",
    "晚上好": "晚安",
    # 資訊科技
    "视频": "影片",
    "視頻": "影片",
    "软件": "軟體",
    "軟件": "軟體",
    "硬件": "硬體",
    "网络": "網路",
    "網絡": "網路",
    "信息": "訊息/資訊",
    "内存": "記憶體",
    "內存": "記憶體",
    "硬盘": "硬碟",
    "硬盤": "硬碟",
    "鼠标": "滑鼠",
    "鼠標": "滑鼠",
    "屏幕": "螢幕",
    "打印": "列印",
    "默认": "預設",
    "默認": "預設",
    "激活": "啟用",
    "登录": "登入",
    "登錄": "登入",
    # 生活用語
    "土豆": "馬鈴薯",
    "西红柿": "番茄",
    "西紅柿": "番茄",
    "酸奶": "優格",
    "出租车": "計程車",
    "出租車": "計程車",
    "公交车": "公車",
    "公交車": "公車",
    "网吧": "網咖",
    "網吧": "網咖",
    "方便面": "泡麵",
    "方便麵": "泡麵",
    "冰激凌": "冰淇淋",
    # 口語
    "立马": "馬上",
    "立馬": "馬上",
    "靠谱": "可靠",
    "靠譜": "可靠",
    "牛逼": "厲害",
    "质量": "品質",
    "質量": "品質",
    "困": "睏",
}


class TaiwanUsageCheck(GTextPlugin):
    def gtp_init(self, plugin_conf: dict, project_conf: dict):
        self.pname = plugin_conf["Core"].get("Name", PROBLEM_TAG + "檢查")
        settings = plugin_conf.get("Settings") or {}

        self.words = dict(DEFAULT_WORDS)

        # extra_words 接受兩種格式：
        #   清單（桌面版 UI 每行一項）："大陸用語→建議用語"，無建議則整行只寫詞
        #   字典（手寫 yaml）：大陸用語: 建議用語
        extra = settings.get("extra_words") or {}
        if isinstance(extra, dict):
            for k, v in extra.items():
                self.words[str(k)] = str(v)
        elif isinstance(extra, list):
            for item in extra:
                item = str(item).strip()
                if not item:
                    continue
                parts = re.split(r"→|->|\t|：|:", item, maxsplit=1)
                word = parts[0].strip()
                hint = parts[1].strip() if len(parts) == 2 else ""
                if word:
                    self.words[word] = hint

        wordlist_file = str(settings.get("wordlist_file") or "")
        if wordlist_file:
            path = wordlist_file
            if not os.path.isabs(path):
                path = os.path.join(os.path.dirname(__file__), path)
            if os.path.isfile(path):
                count = 0
                with open(path, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line or line.startswith("#"):
                            continue
                        parts = re.split(r"\t+| {2,}", line, maxsplit=1)
                        if len(parts) == 2:
                            self.words[parts[0].strip()] = parts[1].strip()
                            count += 1
                LOGGER.info(f"[{self.pname}] 外部詞表載入 {count} 條：{path}")
            else:
                LOGGER.warning(f"[{self.pname}] 找不到外部詞表：{path}")

        # 白名單兩用：
        #   是檢查詞 → 整個移除不檢查（如 質量）
        #   不是檢查詞 → 視為「包含檢查詞的正常詞」，比對前先遮蔽（如 困擾 之於 困）
        self.exclude_words = []
        for w in settings.get("whitelist") or []:
            w = str(w).strip()
            if not w:
                continue
            if w in self.words:
                self.words.pop(w)
            else:
                self.exclude_words.append(w)
        self.exclude_words.sort(key=len, reverse=True)

        # 長詞優先比對，命中後從文本挖掉，避免「出租车」同時再報「出租」這類子字串重複
        self.sorted_words = sorted(self.words, key=len, reverse=True)
        self.hit_counter = {}
        LOGGER.info(f"[{self.pname}] 已載入 {len(self.words)} 條檢查詞")

    def after_dst_processed(self, tran: CSentense) -> CSentense:
        text = tran.post_dst
        if not text:
            return tran

        hits = []
        remain = text
        for ex in self.exclude_words:
            if ex in remain:
                remain = remain.replace(ex, "\x00")
        for w in self.sorted_words:
            if w in remain:
                hint = self.words[w]
                hits.append(f"{w}→{hint}" if hint else w)
                self.hit_counter[w] = self.hit_counter.get(w, 0) + 1
                remain = remain.replace(w, "\x00")
        if not hits:
            return tran

        # 移除前一輪殘留的同類標記，避免重複
        if tran.problem:
            parts = [
                p for p in re.split(r",\s*", tran.problem)
                if p and not p.startswith(PROBLEM_TAG)
            ]
            tran.problem = ", ".join(parts)

        msg = f"{PROBLEM_TAG}：" + "、".join(hits)
        # 結尾補 ", "：find_problems 之後會用 += 直接串接內建問題，
        # 缺分隔符會讓前端的問題類型分組把兩條併成一條
        if tran.problem:
            tran.problem += ", " + msg + ", "
        else:
            tran.problem = msg + ", "
        return tran

    def gtp_final(self):
        if not self.hit_counter:
            LOGGER.info(f"[{self.pname}] 未發現大陸用語")
            return
        total = sum(self.hit_counter.values())
        top = sorted(self.hit_counter.items(), key=lambda x: -x[1])[:10]
        detail = "、".join(f"{w}({c})" for w, c in top)
        LOGGER.info(f"[{self.pname}] 共標記 {total} 處大陸用語，最常見：{detail}")
