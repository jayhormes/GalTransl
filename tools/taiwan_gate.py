#!/usr/bin/env python3
"""taiwan_gate — 簡繁/台灣用語終端閘門

對專案 gt_output（與 transl_cache 同步）做三層處理：
  substring_fix / regex_fix：機械修正（--fix 才寫回，預設只掃描）
  flag：歧義詞清單（永不自動改，輸出報告給 LLM/人工裁量）
  簡體字形掃描：s2t 會變形且不在白名單的字元

規則單一事實來源：Dict/taiwan_gate_rules.yaml（fork 層）
專案級覆寫：<project>/_review/taiwan_gate_project.yaml（選用），格式：
  substring_fix: {舊: 新}         # 專案追加的機械修正（如 鬆太郎: 松太郎）
  regex_fix: [{pattern:, repl:}]  # 專案追加 regex（如 kotoneiro 清 ** 汙染）
  whitelist: [詞, ...]            # 追加遮蔽詞（同 plugin whitelist 語意）
  name_whitelist: [灯夏, ＊＊]    # name 欄/簡體掃描放行的既裁決名字
  skip_fix_keys: [外賣, ...]      # 本專案停用的 fork 修正鍵

用法：
  taiwan_gate.py <project_dir>            # 掃描，輸出報告
  taiwan_gate.py <project_dir> --fix      # 套用機械修正並同步 cache
  taiwan_gate.py <project_dir> --check    # 掃描；有可修殘留則 exit 2（pre-commit 用）

報告：<project>/_review/taiwan_gate_report.json
修正日誌：<project>/_review/taiwan_gate_fixes_<UTC時間戳>.json
"""
import argparse
import datetime
import json
import os
import re
import sys
from collections import Counter

FORK_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RULES_PATH = os.path.join(FORK_DIR, "Dict", "taiwan_gate_rules.yaml")
SHARED_WORDLIST = os.path.join(FORK_DIR, "plugins", "text_taiwan_usage_check",
                               "taiwan_usage_shared.txt")

sys.path.insert(0, FORK_DIR)
try:
    from yaml import safe_load
except ImportError:  # fork venv 一定有；防呆
    print("需要 PyYAML（請用 fork .venv 執行）", file=sys.stderr)
    sys.exit(1)
try:
    from opencc import OpenCC
    _S2T = OpenCC("s2t.json")
except Exception:
    _S2T = None

CJK = re.compile(r"[㐀-鿿]")


def load_rules(project_dir):
    rules = safe_load(open(RULES_PATH, encoding="utf-8"))
    sub = dict(rules.get("substring_fix") or {})
    rex = [(re.compile(r["pattern"]), r["repl"]) for r in rules.get("regex_fix") or []]
    flags = dict(rules.get("flag") or {})
    simp_wl = set(str(rules.get("simp_scan_whitelist_chars") or ""))

    # plugin 共用詞表併入 flag 層（已被 fix 層覆蓋的 key 除外），
    # 讓審查落地後的終端掃描與翻譯期 plugin 看同一份清單
    if os.path.isfile(SHARED_WORDLIST):
        rex_pat = " ".join(p.pattern for p, _ in rex)
        for line in open(SHARED_WORDLIST, encoding="utf-8"):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = re.split(r"\t+| {2,}", line, maxsplit=1)
            if len(parts) == 2:
                k, hint = parts[0].strip(), parts[1].strip()
                if k and k not in sub and k not in flags and k not in rex_pat:
                    flags[k] = hint

    whitelist = []
    name_wl = set()
    # 專案 config 的 plugin whitelist 一併吸收
    cfg_path = os.path.join(project_dir, "config.yaml")
    if os.path.isfile(cfg_path):
        try:
            cfg = safe_load(open(cfg_path, encoding="utf-8")) or {}
            pw = ((cfg.get("plugin") or {}).get("text_taiwan_usage_check") or {}).get("whitelist") or []
            whitelist += [str(w) for w in pw]
        except Exception as e:
            print(f"[warn] config.yaml 解析失敗：{e}", file=sys.stderr)

    proj_rules_path = os.path.join(project_dir, "_review", "taiwan_gate_project.yaml")
    if os.path.isfile(proj_rules_path):
        pr = safe_load(open(proj_rules_path, encoding="utf-8")) or {}
        sub.update(pr.get("substring_fix") or {})
        rex += [(re.compile(r["pattern"]), r["repl"]) for r in pr.get("regex_fix") or []]
        whitelist += [str(w) for w in pr.get("whitelist") or []]
        name_wl |= {str(w) for w in pr.get("name_whitelist") or []}
        simp_wl |= set(str(pr.get("simp_whitelist_chars") or ""))
        for k in pr.get("skip_fix_keys") or []:
            sub.pop(str(k), None)

    # 內建常識白名單（困/攢 等 flag 鍵的合法包含詞，避免誤報淹沒）
    whitelist += ["困難", "困惑", "困境", "窮困", "困擾", "圍困", "被困", "睏",
                  "公里", "里見", "歇斯底里", "早上好像", "晚上好像"]
    whitelist = sorted(set(whitelist), key=len, reverse=True)
    sub_sorted = sorted(sub.items(), key=lambda kv: len(kv[0]), reverse=True)
    flag_sorted = sorted(flags.items(), key=lambda kv: len(kv[0]), reverse=True)
    return sub_sorted, rex, flag_sorted, whitelist, simp_wl, name_wl


def apply_fix(text, sub_sorted, rex):
    """回傳 (新文本, [(規則, 舊, 新), ...])"""
    applied = []
    for old, new in sub_sorted:
        if old in text:
            applied.append(("substring", old, new))
            text = text.replace(old, new)
    for pat, repl in rex:
        new_text, n = pat.subn(repl, text)
        if n:
            applied.append(("regex", pat.pattern, repl))
            text = new_text
    return text, applied


def mask(text, whitelist):
    for w in whitelist:
        if w in text:
            text = text.replace(w, "\x00" * len(w))
    return text


def scan_flags(text, flag_sorted, whitelist):
    hits = []
    remain = mask(text, whitelist)
    for w, hint in flag_sorted:
        if w in remain:
            hits.append((w, hint))
            remain = remain.replace(w, "\x00" * len(w))
    return hits


def scan_simp(text, simp_wl):
    if _S2T is None:
        return []
    out = []
    for ch in set(text):
        if CJK.match(ch) and ch not in simp_wl:
            conv = _S2T.convert(ch)
            if conv != ch and len(conv) == 1:
                out.append(ch)
    return out


def dump_like(raw, data):
    """依原檔格式（壓縮單行 vs 縮排）輸出，避免無謂 reformat 弄髒 diff。"""
    m = re.search(r"\n(\s+)", raw)
    if m:
        out = json.dumps(data, ensure_ascii=False, indent=len(m.group(1)))
    else:
        out = json.dumps(data, ensure_ascii=False)
    if raw.endswith("\n") and not out.endswith("\n"):
        out += "\n"
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("project_dir", nargs="?")
    ap.add_argument("--fix", action="store_true", help="套用機械修正並同步 transl_cache")
    ap.add_argument("--check", action="store_true", help="有可修殘留則 exit 2")
    ap.add_argument("--export-postdict", metavar="PATH",
                    help="把 substring_fix 輸出成 GalTransl 譯後字典（翻譯期防線與閘門同源）")
    args = ap.parse_args()
    if args.export_postdict:
        rules = safe_load(open(RULES_PATH, encoding="utf-8"))
        sub = rules.get("substring_fix") or {}
        with open(args.export_postdict, "w", encoding="utf-8") as f:
            f.write("\n")
            for k, v in sub.items():
                f.write(f"{k}\t{v}\tgate-sync\n")
        print(f"[taiwan_gate] 已輸出 {len(sub)} 條到 {args.export_postdict}")
        return
    if not args.project_dir:
        ap.error("缺 project_dir")
    proj = os.path.abspath(args.project_dir)
    out_dir = os.path.join(proj, "gt_output")
    cache_dir = os.path.join(proj, "transl_cache")
    if not os.path.isdir(out_dir):
        print(f"找不到 {out_dir}", file=sys.stderr)
        sys.exit(1)

    sub_sorted, rex, flag_sorted, whitelist, simp_wl, name_wl = load_rules(proj)

    fixable = Counter()
    flagged = []
    simp_found = []
    name_issues = []
    fixes_log = []
    files_changed = 0

    for fn in sorted(os.listdir(out_dir)):
        if not fn.endswith(".json"):
            continue
        fp = os.path.join(out_dir, fn)
        raw = open(fp, encoding="utf-8").read()
        try:
            data = json.loads(raw)
        except Exception as e:
            print(f"[warn] {fn} 解析失敗：{e}", file=sys.stderr)
            continue
        items = data if isinstance(data, list) else []
        changed = False
        for pos, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            msg = item.get("message")
            idx = item.get("index", pos + 1)
            if isinstance(msg, str) and msg:
                new_msg, applied = apply_fix(msg, sub_sorted, rex)
                if applied:
                    for kind, old, new in applied:
                        fixable[f"{old}→{new}"] += 1
                    if args.fix:
                        item["message"] = new_msg
                        changed = True
                        fixes_log.append({"file": fn, "index": idx, "field": "message",
                                          "old": msg, "new": new_msg,
                                          "rules": [f"{o}→{n}" for _, o, n in applied]})
                base = new_msg if args.fix else msg
                for w, hint in scan_flags(base, flag_sorted, whitelist):
                    flagged.append({"file": fn, "index": idx, "word": w, "hint": hint,
                                    "text": base[:80]})
                for ch in scan_simp(mask(base, sorted(name_wl, key=len, reverse=True)), simp_wl):
                    simp_found.append({"file": fn, "index": idx, "char": ch, "text": base[:60]})
            nm = item.get("name")
            if isinstance(nm, str) and nm and nm not in name_wl:
                for ch in scan_simp(nm, simp_wl):
                    name_issues.append({"file": fn, "index": idx, "name": nm, "char": ch})
        if changed:
            open(fp, "w", encoding="utf-8").write(dump_like(raw, data))
            files_changed += 1

    # cache 同步（獨立於 gt_output，冪等）：pre_dst / proofread_dst / post_dst_preview 跑同一套規則
    cache_fixed = 0
    if args.fix and os.path.isdir(cache_dir):
        for fn in sorted(os.listdir(cache_dir)):
            cp = os.path.join(cache_dir, fn)
            # append 日誌會在下次 compaction 蓋回主檔，必須一併修，否則修正被洗掉
            if fn.endswith(".append.jsonl"):
                lines = open(cp, encoding="utf-8").read().splitlines()
                jchanged = False
                out_lines = []
                for ln in lines:
                    if ln.strip():
                        try:
                            ce = json.loads(ln)
                        except Exception:
                            out_lines.append(ln)
                            continue
                        ch = False
                        for field in ("pre_dst", "proofread_dst", "post_dst_preview"):
                            v = ce.get(field)
                            if isinstance(v, str) and v:
                                nv, ap2 = apply_fix(v, sub_sorted, rex)
                                if ap2:
                                    ce[field] = nv
                                    ch = True
                                    cache_fixed += 1
                        if ch:
                            jchanged = True
                            out_lines.append(json.dumps(ce, ensure_ascii=False,
                                                        separators=(",", ":")))
                        else:
                            out_lines.append(ln)
                    else:
                        out_lines.append(ln)
                if jchanged:
                    open(cp, "w", encoding="utf-8").write("\n".join(out_lines) + "\n")
                continue
            if not fn.endswith(".json"):
                continue
            craw = open(cp, encoding="utf-8").read()
            try:
                cdata = json.loads(craw)
            except Exception:
                continue
            if not isinstance(cdata, list):
                continue
            cchanged = False
            for ce in cdata:
                if not isinstance(ce, dict):
                    continue
                for field in ("pre_dst", "proofread_dst", "post_dst_preview"):
                    v = ce.get(field)
                    if isinstance(v, str) and v:
                        nv, ap2 = apply_fix(v, sub_sorted, rex)
                        if ap2:
                            ce[field] = nv
                            cchanged = True
                            cache_fixed += 1
            if cchanged:
                open(cp, "w", encoding="utf-8").write(dump_like(craw, cdata))

    review_dir = os.path.join(proj, "_review")
    os.makedirs(review_dir, exist_ok=True)
    report = {
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "mode": "fix" if args.fix else "scan",
        "fixable_or_fixed": dict(fixable.most_common()),
        "fixable_total": sum(fixable.values()),
        "flagged_total": len(flagged),
        "flagged": flagged,
        "simplified_chars_total": len(simp_found),
        "simplified_chars": simp_found,
        "name_field_issues": name_issues,
    }
    with open(os.path.join(review_dir, "taiwan_gate_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    if fixes_log:
        ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
        with open(os.path.join(review_dir, f"taiwan_gate_fixes_{ts}.json"), "w", encoding="utf-8") as f:
            json.dump(fixes_log, f, ensure_ascii=False, indent=1)

    verb = "已修正" if args.fix else "可修正"
    print(f"[taiwan_gate] {os.path.basename(proj)}：{verb} {sum(fixable.values())} 處"
          f"（{files_changed} 檔寫回）" if args.fix else
          f"[taiwan_gate] {os.path.basename(proj)}：{verb} {sum(fixable.values())} 處")
    for k, v in fixable.most_common(12):
        print(f"    {k}: {v}")
    if args.fix:
        print(f"    cache 欄位同步修正 {cache_fixed} 處")
    print(f"  歧義待裁量 {len(flagged)} 處、簡體字形 {len(simp_found)} 處、name 欄 {len(name_issues)} 處")
    print(f"  報告：_review/taiwan_gate_report.json")

    if args.check and (sum(fixable.values()) > 0 or simp_found):
        print("[taiwan_gate] CHECK FAILED：仍有機械可修殘留，請先跑 --fix", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
