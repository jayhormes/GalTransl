import re

from GalTransl import LOGGER
from GalTransl.CSentense import CSentense
from GalTransl.GTPlugin import GTextPlugin

PROBLEM_TAG = "方向風險"

# 依日文「原文」文法結構標記方向性風險（使役/授受/受身/多人名），不判斷譯文對錯。
# 定位：高召回的人工複核候選產生器——「誰對誰做了什麼」的錯誤無法由本地模型可靠判定
# （lab6：27B 使役判定反轉；lab7：9B 角色抽取全錯），只能標風險交人眼或雲端裁決。
# 實測基率（biniku 64,673 行）：使役 0.5%／授受 1.0%／受身 2.1%／多人名 0.3%，去重 3.8%。

DEFAULT_PATTERNS = {
    "使役": r"させ",
    "授受": r"くれる|くれた|くれて|くれれ|もらう|もらっ|もらえ|あげる|あげて|あげた|あげよう",
    "受身": r"られ|されて|された|される",
}


class DirectionRiskCheck(GTextPlugin):
    def gtp_init(self, plugin_conf: dict, project_conf: dict):
        self.pname = plugin_conf["Core"].get("Name", PROBLEM_TAG + "檢查")
        settings = plugin_conf.get("Settings") or {}

        classes = settings.get("classes") or list(DEFAULT_PATTERNS) + ["多人名"]
        self.patterns = {}
        for cls, pat in DEFAULT_PATTERNS.items():
            if cls in classes:
                extra = (settings.get("extra_patterns") or {}).get(cls)
                if extra:
                    pat = pat + "|" + "|".join(extra)
                self.patterns[cls] = re.compile(pat)

        # 多人名：同句出現 ≥ min_names 個不同人物名（人名表由設定提供，空表則停用該類）
        self.names = [str(n) for n in (settings.get("names") or [])]
        self.min_names = int(settings.get("min_names", 2))
        self.check_multi_name = "多人名" in classes and bool(self.names)

        # 降噪選項：僅當譯文含明示人稱/人名時才標記（方向錯誤通常以人稱形式顯形）
        self.require_pronoun_in_dst = bool(settings.get("require_pronoun_in_dst", False))
        self._dst_pron = re.compile("[我你妳他她]" + ("|" + "|".join(map(re.escape, self.names)) if self.names else ""))

        LOGGER.info(
            f"[{self.pname}] 啟用類別：{list(self.patterns)}"
            + ("＋多人名" if self.check_multi_name else "")
            + ("；僅譯文含人稱才標" if self.require_pronoun_in_dst else "")
        )

    def after_dst_processed(self, tran: CSentense) -> CSentense:
        src = tran.pre_src or ""
        if not src.strip():
            return tran

        hits = [cls for cls, pat in self.patterns.items() if pat.search(src)]
        if self.check_multi_name:
            if sum(1 for n in self.names if n in src) >= self.min_names:
                hits.append("多人名")
        if not hits:
            return tran
        if self.require_pronoun_in_dst and not self._dst_pron.search(tran.post_dst or tran.pre_dst or ""):
            return tran

        msg = f"{PROBLEM_TAG}:{'+'.join(hits)}"

        # 重跑（rebuild）時先清掉自己上次的標記，避免重複累積
        if tran.problem:
            parts = [
                p for p in re.split(r",\s*", tran.problem)
                if p and not p.startswith(PROBLEM_TAG)
            ]
            tran.problem = ", ".join(parts)

        # 結尾補 ", "：find_problems 之後會用 += 直接串接內建問題，
        # 不補分隔會黏在一起
        if tran.problem:
            tran.problem += ", " + msg + ", "
        else:
            tran.problem = msg + ", "
        return tran
