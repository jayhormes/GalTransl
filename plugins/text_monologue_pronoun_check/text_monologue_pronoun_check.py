import re

from GalTransl import LOGGER
from GalTransl.CSentense import CSentense
from GalTransl.GTPlugin import GTextPlugin

PROBLEM_TAG = "獨白超譯人稱"

# 日文原文中可視為「確實有此人稱」的證據詞；原文完全沒有證據詞、
# 譯文卻冒出該人稱時才報告（內建「独白男他」只看譯文，不比對原文）
JP_FIRST = [
    "私", "わたし", "わたくし", "あたし", "あたくし", "ワタシ", "アタシ",
    "僕", "ぼく", "ボク", "俺", "おれ", "オレ", "おら", "オラ",
    "わし", "ワシ", "儂", "自分", "我", "吾", "拙者",
    # 「うち」不收：假名うち多為「〜のうちに」等用法，會大量漏報
]
JP_SECOND = [
    "あなた", "アナタ", "あんた", "アンタ", "貴方", "貴女", "貴男", "貴殿",
    "君", "きみ", "キミ",  # 注意：人名後綴「〜君」也會命中，屬於保守放行
    "お前", "おまえ", "オマエ", "おめえ", "おめー",
    "てめえ", "てめぇ", "テメエ", "テメェ", "手前",
    "貴様", "きさま", "キサマ", "お宅", "おたく", "おぬし", "お主", "そなた", "汝",
]
JP_THIRD_NEUTRAL = [
    "あいつ", "アイツ", "こいつ", "コイツ", "そいつ", "ソイツ",
    "奴", "やつ", "ヤツ", "あの人", "あの方", "この人", "その人",
]
JP_THIRD_MALE = ["彼", "あの男", "その男", "あの子"] + JP_THIRD_NEUTRAL
JP_THIRD_FEMALE = ["彼女", "あの女", "その女", "あの子", "あの娘", "その子"] + JP_THIRD_NEUTRAL

# 譯文側的排除詞：含該字但非人稱用法，先從譯文挖掉再判定
DST_EXCLUDES = {
    "我": ["自我", "忘我", "無我", "无我", "我行我素"],
    "你": ["迷你"],
    "妳": [],
    "他": [
        "其他", "他們", "他们", "他人", "他鄉", "他乡", "他國", "他国",
        "他日", "他山", "吉他", "維他命", "维他命",
    ],
    "她": [],
}

CATEGORIES = {
    "我": {"evidence": JP_FIRST, "src_strip": []},
    "你": {"evidence": JP_SECOND, "src_strip": []},
    "妳": {"evidence": JP_SECOND, "src_strip": []},
    # 檢查「他」前先把原文的「彼女」挖掉，避免彼女的「彼」被當成男性證據
    "他": {"evidence": JP_THIRD_MALE, "src_strip": ["彼女"]},
    "她": {"evidence": JP_THIRD_FEMALE, "src_strip": []},
}


class MonologuePronounCheck(GTextPlugin):
    def gtp_init(self, plugin_conf: dict, project_conf: dict):
        self.pname = plugin_conf["Core"].get("Name", PROBLEM_TAG + "檢查")
        settings = plugin_conf.get("Settings") or {}

        self.check_chars = [
            str(c) for c in (settings.get("check_chars") or list(CATEGORIES))
            if str(c) in CATEGORIES
        ]
        self.also_check_dialogue = bool(settings.get("also_check_dialogue", False))

        self.evidence = {c: list(CATEGORIES[c]["evidence"]) for c in CATEGORIES}
        extra_ev = settings.get("extra_evidence") or {}
        if isinstance(extra_ev, dict):
            for c, words in extra_ev.items():
                if str(c) in self.evidence and isinstance(words, list):
                    self.evidence[str(c)].extend(str(w) for w in words)

        self.excludes = {c: list(DST_EXCLUDES[c]) for c in DST_EXCLUDES}
        extra_ex = settings.get("extra_excludes") or {}
        if isinstance(extra_ex, dict):
            for c, words in extra_ex.items():
                if str(c) in self.excludes and isinstance(words, list):
                    self.excludes[str(c)].extend(str(w) for w in words)

        self.hit_counter = {}
        LOGGER.info(
            f"[{self.pname}] 檢查人稱：{'、'.join(self.check_chars)}"
            f"（{'含對話' if self.also_check_dialogue else '僅獨白'}）"
        )

    def after_dst_processed(self, tran: CSentense) -> CSentense:
        if not tran.post_dst:
            return tran
        if tran.speaker and not self.also_check_dialogue:
            return tran

        src = tran.pre_src or ""
        hits = []
        for ch in self.check_chars:
            dst = tran.post_dst
            for w in sorted(self.excludes.get(ch, []), key=len, reverse=True):
                dst = dst.replace(w, "\x00")
            count = dst.count(ch)
            if count == 0:
                continue
            src_check = src
            for w in CATEGORIES[ch]["src_strip"]:
                src_check = src_check.replace(w, "\x00")
            if any(ev in src_check for ev in self.evidence[ch]):
                continue
            hits.append(f"{ch}×{count}" if count > 1 else ch)
            self.hit_counter[ch] = self.hit_counter.get(ch, 0) + count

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
            LOGGER.info(f"[{self.pname}] 未發現原文無人稱、譯文有人稱的句子")
            return
        total = sum(self.hit_counter.values())
        detail = "、".join(
            f"{c}({n})" for c, n in sorted(self.hit_counter.items(), key=lambda x: -x[1])
        )
        LOGGER.info(f"[{self.pname}] 共標記 {total} 處超譯人稱：{detail}")
