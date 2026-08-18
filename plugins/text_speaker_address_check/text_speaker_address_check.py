"""Speaker address checker for GalTransl.

Verifies that each speaker addresses other characters with the expected
form (e.g. speaker 乙葉 must say 拓也老師, never 拓也先生), tolerating
arbitrary symbols inserted between characters (拓也……醫生, 拓～也～老～師).
Mismatches are written to the `problem` field (tag 稱呼異常) so they can be
retranslated via `retranslKey`.
"""
import csv
import os
import re

from GalTransl import LOGGER
from GalTransl.CSentense import CSentense
from GalTransl.GTPlugin import GTextPlugin

PROBLEM_TAG = "稱呼異常"

# Title suffixes recognized after a name (Traditional & Simplified; longest match first)
DEFAULT_TITLES = [
    "老師", "老师", "先生", "醫生", "医生", "醫師", "医师", "大夫",
    "同學", "同学", "前輩", "前辈", "學長", "学长", "學姐", "学姐",
    "學弟", "学弟", "學妹", "学妹", "小姐", "女士", "夫人", "大人",
    "殿下", "陛下", "隊長", "队长", "部長", "部长", "會長", "会长",
    "社長", "社长", "老闆", "老板", "教練", "教练", "店長", "店长",
    "護士", "护士", "小姊姊", "小姐姐", "姊姊", "姐姐", "哥哥", "弟弟",
    "妹妹", "叔叔", "大叔", "阿姨", "姨媽", "姨妈", "爺爺", "爷爷",
    "奶奶", "婆婆", "大小姐", "少爺", "少爷", "少夫人",
    "樣", "桑", "君", "醬", "酱", "氏", "殿",
]

# Symbols allowed between the name and the title (and between characters).
# Sentence enders like 。！？； are excluded so a title is never joined
# across a sentence boundary.
DEFAULT_JOIN_CHARS = "　 ・·‧、，,…‥⋯—―－‐-〜～~ー＊*♪♡♥☆★"


class SpeakerAddressCheck(GTextPlugin):
    def gtp_init(self, plugin_conf: dict, project_conf: dict):
        self.pname = plugin_conf["Core"].get("Name", PROBLEM_TAG + "檢查")
        settings = plugin_conf.get("Settings") or {}

        join_chars = str(settings.get("join_chars") or DEFAULT_JOIN_CHARS)
        self.join_set = set(join_chars)
        join_pat = "[" + re.escape(join_chars) + "]*"

        titles = list(DEFAULT_TITLES)
        for t in settings.get("extra_titles") or []:
            if str(t) and str(t) not in titles:
                titles.append(str(t))
        titles.sort(key=len, reverse=True)

        def fuzzy(word):
            # Allow separator symbols between every character: 拓也 -> 拓[symbols]*也
            return join_pat.join(re.escape(c) for c in word)

        title_alt = "|".join(fuzzy(t) for t in titles)

        def make_rule(speakers, name, allow, forbid):
            return {
                "speakers": [str(s) for s in speakers],
                "name": name,
                "allow": allow,
                "allow_set": set(allow),
                "pattern": re.compile(
                    fuzzy(name) + "(?:" + join_pat + "(" + title_alt + "))?"
                ),
                "forbid": [
                    (str(w), re.compile(fuzzy(str(w)))) for w in forbid
                ],
            }

        self.rules = []
        for i, r in enumerate(settings.get("rules") or []):
            if not isinstance(r, dict) or not r.get("name"):
                LOGGER.warning(f"[{self.pname}] 第{i+1}條規則缺 name，略過：{r}")
                continue
            speakers = r.get("speaker", "*")
            if not isinstance(speakers, list):
                speakers = [speakers]
            self.rules.append(make_rule(
                speakers,
                str(r["name"]),
                [str(a) for a in (r.get("allow") or [])],
                [str(w) for w in (r.get("forbid") or [])],
            ))

        # Address matrix: rows = speakers, columns = addressee anchor names,
        # cells = allowed forms ("/"-separated). Special rows: "*" applies to
        # all speakers; a 禁詞 row lists anchor-free forbidden words per column.
        matrix_file = str(settings.get("matrix_file") or "")
        if matrix_file:
            if not os.path.isabs(matrix_file):
                # Relative path: try the project dir first (the table travels
                # with the project), then the plugin dir
                project_dir = str(project_conf.get("project_dir") or "")
                cands = [
                    os.path.join(base, matrix_file)
                    for base in (project_dir, os.path.dirname(os.path.abspath(__file__)))
                    if base
                ]
                matrix_file = next((c for c in cands if os.path.isfile(c)), cands[-1])
            self.rules.extend(self._load_matrix(matrix_file, make_rule))

        self.hit_counter = {}
        LOGGER.info(
            f"[{self.pname}] 已載入 {len(self.rules)} 條稱呼規則、"
            f"{len(titles)} 個稱謂後綴"
        )

    def _load_matrix(self, path, make_rule):
        if not os.path.isfile(path):
            LOGGER.warning(f"[{self.pname}] 找不到稱呼表：{path}")
            return []
        try:
            try:
                with open(path, "r", encoding="utf-8-sig", newline="") as f:
                    rows = [r for r in csv.reader(f) if any(c.strip() for c in r)]
            except UnicodeDecodeError:
                # Excel's legacy "CSV" format is CP950 on zh-TW systems; retry with it
                with open(path, "r", encoding="cp950", newline="") as f:
                    rows = [r for r in csv.reader(f) if any(c.strip() for c in r)]
        except Exception as e:
            # An exception escaping gtp_init would get the whole plugin
            # removed by GalTransl, so log the error and continue without rules
            LOGGER.error(f"[{self.pname}] 稱呼表讀取失敗，略過（{path}）：{e}")
            return []
        if len(rows) < 2:
            LOGGER.warning(f"[{self.pname}] 稱呼表無資料：{path}")
            return []

        anchors = [c.strip() for c in rows[0][1:]]
        rules = []
        for row in rows[1:]:
            speaker_cell = row[0].strip()
            cells = [c.strip() for c in row[1:]]
            is_forbid_row = speaker_cell in ("禁詞", "禁词")
            # The speaker cell may hold "/"-separated aliases (e.g. 昭彦/昭彥);
            # 獨白 marks lines with no speaker (monologue)
            if speaker_cell == "*":
                speakers = ["*"]
            elif speaker_cell in ("獨白", "独白"):
                speakers = [""]
            else:
                speakers = [
                    s.strip() for s in re.split(r"[/／]", speaker_cell) if s.strip()
                ]
            if not speakers and not is_forbid_row:
                LOGGER.warning(f"[{self.pname}] 稱呼表有一列說話者為空，略過該列")
                continue
            for anchor, cell in zip(anchors, cells):
                if not anchor or not cell:
                    continue
                forms = [w.strip() for w in re.split(r"[/／]", cell) if w.strip()]
                if not forms:
                    continue
                if is_forbid_row:
                    # Forbid-only rule: skip the anchored scan (pattern=None)
                    rule = make_rule(["*"], anchor, [], forms)
                    rule["pattern"] = None
                    rules.append(rule)
                else:
                    rules.append(make_rule(speakers, anchor, forms, []))
        LOGGER.info(
            f"[{self.pname}] 已從稱呼表載入 {len(rules)} 條規則"
            f"（{os.path.basename(path)}）"
        )
        return rules

    def _speaker_names(self, speaker):
        if isinstance(speaker, list):
            return [str(s) for s in speaker]
        return [str(speaker or "")]

    def _canon(self, text):
        return "".join(c for c in text if c not in self.join_set)

    def after_dst_processed(self, tran: CSentense) -> CSentense:
        if not tran.post_dst or not self.rules:
            return tran
        sp_names = self._speaker_names(tran.speaker)

        hits = []
        for rule in self.rules:
            if "*" not in rule["speakers"] and not any(
                s in rule["speakers"] for s in sp_names
            ):
                continue
            for m in rule["pattern"].finditer(tran.post_dst) if rule["pattern"] else []:
                title = self._canon(m.group(1)) if m.group(1) else ""
                form = rule["name"] + title
                if form in rule["allow_set"]:
                    continue
                shown = form if title else f"{form}(未帶稱謂)"
                expect = "/".join(rule["allow"]) or "?"
                msg = f"{shown}→應:{expect}"
                if msg not in hits:
                    hits.append(msg)
                    self.hit_counter[form] = self.hit_counter.get(form, 0) + 1
            for word, pat in rule["forbid"]:
                if pat.search(tran.post_dst):
                    msg = f"禁詞:{word}"
                    if msg not in hits:
                        hits.append(msg)
                        self.hit_counter[word] = self.hit_counter.get(word, 0) + 1
        if not hits:
            return tran

        # Drop stale markers of this type left from a previous round
        if tran.problem:
            parts = [
                p for p in re.split(r",\s*", tran.problem)
                if p and not p.startswith(PROBLEM_TAG)
            ]
            tran.problem = ", ".join(parts)
        msg = f"{PROBLEM_TAG}：" + "、".join(hits)
        # Keep the trailing ", ": find_problems later appends built-in problems
        # with "+=", and without a separator the frontend's problem-type
        # grouping merges two entries into one
        if tran.problem:
            tran.problem += ", " + msg + ", "
        else:
            tran.problem = msg + ", "
        return tran

    def gtp_final(self):
        if not self.hit_counter:
            LOGGER.info(f"[{self.pname}] 未發現稱呼異常")
            return
        total = sum(self.hit_counter.values())
        detail = "、".join(
            f"{w}({c})"
            for w, c in sorted(self.hit_counter.items(), key=lambda x: -x[1])[:10]
        )
        LOGGER.info(f"[{self.pname}] 共標記 {total} 處稱呼異常，最常見：{detail}")
