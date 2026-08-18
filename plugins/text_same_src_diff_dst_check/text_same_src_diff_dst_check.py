import json
import os
import re

from GalTransl import LOGGER
from GalTransl.CSentense import CSentense
from GalTransl.GTPlugin import GTextPlugin

PROBLEM_TAG = "同文異譯"
KEY_SEP = ""
STATE_FILENAME = "同文異譯報告.json"
REPORT_FILENAME = "同文異譯報告.txt"


def _cget(obj, key, old_key, default=""):
    # 兼容新舊快取 key 名（pre_src/pre_jp、pre_dst/pre_zh…）
    v = obj.get(key)
    if v is None or v == "":
        v = obj.get(old_key)
    if v is None or v == "":
        return default
    return v


class SameSrcDiffDstCheck(GTextPlugin):
    def gtp_init(self, plugin_conf: dict, project_conf: dict):
        self.pname = plugin_conf["Core"].get("Name", PROBLEM_TAG + "檢查")
        settings = plugin_conf.get("Settings") or {}
        self.with_speaker = bool(settings.get("with_speaker", True))
        self.min_src_len = int(settings.get("min_src_len", 3))
        self.ignore_srcs = {str(x) for x in (settings.get("ignore_srcs") or [])}
        self.write_report = bool(settings.get("write_report", True))
        self.project_dir = str(project_conf.get("project_dir") or "")

        self.src_files = {}        # key -> 出現過的快取檔名集合
        self.known_conflicts = {}  # key -> 已知譯法數（快取掃描 + 上輪報告）
        self.live = {}             # key -> {譯文: 次數}，本輪實際流經的句子
        self.marked = 0

        self._scan_cache()
        self._load_state()
        LOGGER.info(
            f"[{self.pname}] 啟動：已知同文異譯 {len(self.known_conflicts)} 組"
            f"（快取掃描＋上輪報告）"
        )

    def _make_key(self, speaker, src):
        sp = ""
        if self.with_speaker:
            if isinstance(speaker, list):
                sp = "/".join(str(s) for s in speaker)
            else:
                sp = str(speaker or "")
        return sp + KEY_SEP + src

    def _scan_cache(self):
        cache_dir = os.path.join(self.project_dir, "transl_cache")
        if not os.path.isdir(cache_dir):
            return
        groups = {}
        for root, _, files in os.walk(cache_dir):
            for fn in files:
                if not fn.endswith(".json"):
                    continue
                fpath = os.path.join(root, fn)
                try:
                    with open(fpath, "r", encoding="utf-8") as f:
                        entries = json.load(f)
                except Exception as e:
                    LOGGER.warning(f"[{self.pname}] 快取讀取失敗，略過 {fn}：{e}")
                    continue
                if not isinstance(entries, list):
                    continue
                rel = os.path.relpath(fpath, cache_dir)
                for e in entries:
                    if not isinstance(e, dict):
                        continue
                    src = str(_cget(e, "pre_src", "pre_jp")).strip()
                    if len(src) < self.min_src_len or src in self.ignore_srcs:
                        continue
                    dst = str(
                        _cget(e, "proofread_dst", "proofread_zh")
                        or _cget(e, "pre_dst", "pre_zh")
                    ).strip()
                    if not dst or "(Failed)" in dst:
                        continue
                    key = self._make_key(e.get("name", ""), src)
                    self.src_files.setdefault(key, set()).add(rel)
                    groups.setdefault(key, set()).add(dst)
        for key, dsts in groups.items():
            if len(dsts) >= 2:
                self.known_conflicts[key] = len(dsts)

    def _load_state(self):
        # 上輪報告的 json 版：讓本輪一開始就知道哪些組要標，
        # 補快取掃描抓不到的情況（例如快取還沒寫完整就中斷過）
        path = os.path.join(self.project_dir, STATE_FILENAME)
        if not os.path.isfile(path):
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                state = json.load(f)
            for key, n in (state.get("conflicts") or {}).items():
                self.known_conflicts[key] = max(int(n), self.known_conflicts.get(key, 0))
        except Exception as e:
            LOGGER.warning(f"[{self.pname}] 上輪報告載入失敗：{e}")

    def after_dst_processed(self, tran: CSentense) -> CSentense:
        if not tran.post_dst:
            return tran
        src = (tran.pre_src or "").strip()
        if len(src) < self.min_src_len or src in self.ignore_srcs:
            return tran
        key = self._make_key(tran.speaker, src)
        dmap = self.live.setdefault(key, {})
        dst = tran.post_dst.strip()
        dmap[dst] = dmap.get(dst, 0) + 1
        if len(dmap) >= 2:
            self.known_conflicts[key] = max(len(dmap), self.known_conflicts.get(key, 0))
        n = self.known_conflicts.get(key, 0)
        if n < 2:
            return tran

        # 移除前一輪殘留的同類標記，避免重複
        if tran.problem:
            parts = [
                p for p in re.split(r",\s*", tran.problem)
                if p and not p.startswith(PROBLEM_TAG)
            ]
            tran.problem = ", ".join(parts)
        msg = f"{PROBLEM_TAG}：{n}種譯法"
        # 結尾補 ", "：find_problems 之後會用 += 直接串接內建問題
        if tran.problem:
            tran.problem += ", " + msg + ", "
        else:
            tran.problem = msg + ", "
        self.marked += 1
        return tran

    def gtp_final(self):
        conflicts = {k: v for k, v in self.live.items() if len(v) >= 2}
        if not conflicts:
            LOGGER.info(f"[{self.pname}] 本輪未發現同文異譯")
            return
        n_sent = sum(sum(v.values()) for v in conflicts.values())
        LOGGER.info(
            f"[{self.pname}] 共 {len(conflicts)} 組同文異譯"
            f"（涉及 {n_sent} 句，本輪已標記 {self.marked} 句）"
        )
        if not self.write_report or not self.project_dir:
            return
        try:
            self._write_report(conflicts)
        except Exception as e:
            LOGGER.error(f"[{self.pname}] 報告寫入失敗：{e}")

    def _write_report(self, conflicts):
        txt_path = os.path.join(self.project_dir, REPORT_FILENAME)
        lines = [f"{PROBLEM_TAG}報告：共 {len(conflicts)} 組", "=" * 40]
        order = sorted(conflicts.items(), key=lambda kv: -sum(kv[1].values()))
        for key, dmap in order:
            speaker, src = key.split(KEY_SEP, 1)
            lines.append("")
            lines.append(f"◆ {f'【{speaker}】' if speaker else ''}{src}")
            for dst, cnt in sorted(dmap.items(), key=lambda kv: -kv[1]):
                lines.append(f"  {cnt}次| {dst}")
            files = sorted(self.src_files.get(key, []))
            if files:
                lines.append(f"  出處：{'、'.join(files)}")
        with open(txt_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        state_path = os.path.join(self.project_dir, STATE_FILENAME)
        with open(state_path, "w", encoding="utf-8") as f:
            json.dump(
                {"conflicts": {k: len(v) for k, v in conflicts.items()}},
                f, ensure_ascii=False, indent=1,
            )
        LOGGER.info(f"[{self.pname}] 報告已寫入：{txt_path}")
