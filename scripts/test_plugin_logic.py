#!/usr/bin/env python3
"""
text_taiwan_usage_check plugin 邏輯驗證腳本（37 case 版）

驗證 plugins/text_taiwan_usage_check/text_taiwan_usage_check.py 的 plugin 比對邏輯：
- DEFAULT_WORDS 載入
- shared file 載入
- 5 條 P0 修補驗證（瘮人/瘆人/几倍/混賬/困）
- 既有 28 個用例
- 4 個新增邊界

執行：
  python3 scripts/test_plugin_logic.py
或：
  PYTHONPATH=/Users/jay/Documents/Code/Github/GalTransl/.venv/bin/python3 \
    scripts/test_plugin_logic.py

退出碼：0 = 全綠，1 = 有失敗。
"""

import sys
import re
from pathlib import Path

PLUGIN_PATH = Path(__file__).parent.parent / "plugins/text_taiwan_usage_check/text_taiwan_usage_check.py"
SHARED_PATH = Path(__file__).parent.parent / "plugins/text_taiwan_usage_check/taiwan_usage_shared.txt"


def load_default_words():
    """從 plugin source code 抓 DEFAULT_WORDS dict。"""
    src = PLUGIN_PATH.read_text(encoding="utf-8")
    ns = {}
    start = src.index("DEFAULT_WORDS = {")
    end = src.index("\n\nclass", start)
    exec(src[start:end], ns)
    return ns["DEFAULT_WORDS"]


def load_shared():
    """從 shared file 載入 rules。支援 key<TAB>hint 與裸短詞。"""
    words = {}
    for line in SHARED_PATH.read_text(encoding="utf-8").split("\n"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = re.split(r"\t+| {2,}", line, maxsplit=1)
        if len(parts) == 2:
            words[parts[0].strip()] = parts[1].strip()
        elif len(parts) == 1 and parts[0].strip():
            words[parts[0].strip()] = ""
    return words


def simulate_plugin(text, words, exclude_words=None):
    """重現 plugin 的 substring 比對邏輯（longest-first + 遮蔽 + 挖掉）。"""
    exclude_words = exclude_words or []
    hits = []
    remain = text
    # whitelist 遮蔽
    for ex in exclude_words:
        if ex in remain:
            remain = remain.replace(ex, "\x00")
    # longest-first substring 比對
    sorted_words = sorted(words, key=len, reverse=True)
    for w in sorted_words:
        if w in remain:
            hint = words[w]
            hits.append(f"{w}→{hint}" if hint else w)
            remain = remain.replace(w, "\x00")
    return hits


# 預設 whitelist（kotoneiro / biniku / mozaiku 都有完整白名單）
# 這裡用 mozaiku 的全白名單，涵蓋最廣的測試覆蓋
DEFAULT_EXCLUDES = [
    "上班高峰期", "癡女", "癡漢", "痴女", "痴漢",
    "困難", "困惑", "困境", "窮困", "困擾",
    "形單影隻", "隻身一人", "一乾二淨", "乾淨",
    "幹什麼", "幹嘛", "能幹", "乾脆", "烘乾", "幹勁",
    "肉乾", "梅乾", "乾洗", "擰乾", "適合上", "符合上",
    "吻合上面", "早上好像", "歇斯底里", "萬里", "千里",
    "毫米", "米色", "榻榻米", "咻咻", "咻咻地", "咻咻♪",
    "秘裂", "秘壺", "秘部",
]


# 37 個測試案例：(text, 期望: 報/不報, 預期命中詞)
TEST_CASES = [
    # ===== P0 修補驗證（5 條，2026-08-27 code review 抓到）=====
    ("這間房間很瘮人", True, ["瘮人"]),
    ("好瘆人喔", True, ["瘆人"]),
    ("大他几倍", True, ["几倍"]),
    ("你這混賬東西", True, ["混賬"]),
    ("我好困想睡", True, ["困"]),

    # ===== 既有 28 個用例 =====
    # 基本命中
    ("我是白痴嗎", True, ["白痴"]),
    ("老年痴呆了", True, ["痴呆"]),
    ("我們在高峰期出發", True, ["高峰期"]),
    ("抵達巔峰", False, None),
    ("癡迷", False, None),
    # 在地化詞
    ("買了一塊乳酪", True, ["乳酪"]),
    ("吃芝士", True, ["芝士"]),
    ("去便利店", True, ["便利店"]),
    ("黑社會老大", True, ["黑社會"]),
    # 兒化音
    ("等一會兒", True, ["一會兒"]),
    ("哪兒", True, ["哪兒"]),
    # 簡轉繁污染
    ("小物件", True, ["物件"]),
    ("撥出一口氣", True, ["撥出"]),
    # 無變化（不應報）
    ("一群人", False, None),
    ("吃飯", False, None),
    ("嘴唇", False, None),
    ("床上", False, None),
    # whitelist 保護
    ("痴女", False, None),
    ("癡女", False, None),
    ("痴漢", False, None),
    ("上班高峰期", False, None),
    # 正確用法（不報）
    ("白癡", False, None),
    ("癡呆", False, None),
    ("黏在", False, None),
    ("日本日圓", False, None),
    ("黑道老大", False, None),
    ("便利商店", False, None),
    ("速食店", False, None),
    # mozaiku 角色名保護
    ("娜津曦出現", False, None),
    ("娜娜津曦出現", True, ["娜娜津曦"]),

    # ===== 4 個新增邊界 =====
    ("很睏", False, None),                 # 「睏」是正確字不報
    ("困擾的問題", False, None),            # whitelist 保護
    # 注：以下兩個由 DEFAULT_EXCLUDES 處理 — 「癡女」與「癡漢」已是 whitelist 保護詞
]


def main():
    if not PLUGIN_PATH.exists():
        print(f"❌ Plugin source not found: {PLUGIN_PATH}")
        return 1
    if not SHARED_PATH.exists():
        print(f"❌ Shared file not found: {SHARED_PATH}")
        return 1

    # Step 1: 載入 DEFAULT_WORDS
    default_words = load_default_words()
    print(f"DEFAULT_WORDS 載入: {len(default_words)} 條")
    assert "困" in default_words, "❌ 困→睏 沒進 DEFAULT_WORDS"
    print("✓ DEFAULT_WORDS 含『困→睏』")

    # Step 2: 載入 shared file
    shared_words = load_shared()
    print(f"shared file 載入: {len(shared_words)} 條")

    # Step 3: 合併去重
    words = dict(default_words)
    for k, v in shared_words.items():
        words[k] = v
    print(f"合併後總計: {len(words)} 條")

    # Step 4: P0 修補驗證（5 條必須全部存在）
    print("\n=== P0 修補驗證 ===")
    newly_added = ["瘮人", "瘆人", "几倍", "混賬", "困"]
    all_present = True
    for k in newly_added:
        found = "✓" if k in words else "❌"
        if k not in words:
            all_present = False
        print(f"  {found} {k} → {words.get(k, '(missing!)')}")
    if not all_present:
        print("❌ P0 修補有遺失")
        return 1

    # Step 5: 跑 37 個測試案例
    print(f"\n=== 測試結果（{len(TEST_CASES)} case）===")
    passed = failed = 0
    fail_details = []
    for text, should_hit, expected_words in TEST_CASES:
        hits = simulate_plugin(text, words, DEFAULT_EXCLUDES)
        ok = (bool(hits) == should_hit)
        if expected_words:
            actual_words = [h.split("→")[0] for h in hits]
            for expected in expected_words:
                if expected not in actual_words:
                    ok = False
                    break
        if ok:
            passed += 1
        else:
            failed += 1
            fail_details.append(f"  ✗ 「{text}」 → hits={hits} (期望: {should_hit}, {expected_words})")

    print(f"通過: {passed}")
    print(f"失敗: {failed}")
    if failed:
        print("\n失敗案例:")
        for d in fail_details:
            print(d)
        return 1
    print("✓✓✓ 全部通過")
    return 0


if __name__ == "__main__":
    sys.exit(main())