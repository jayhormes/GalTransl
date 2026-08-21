"""串流退化偵測：單字連跑／2 字循環／3 字循環超過閾值視為模型退化輸出。

閾值以真實 galgame 語料實測的合法重複上限校準（單字 20、2 字循環 12、3 字循環 6，
如 ～×20、めりめり×12、ずっ…×6 均為合法文本）再乘 ~2.5 安全係數，
確保 H 場景擬聲重複永不誤觸；真正的退化循環通常達數百字元，遠超閾值。

只判定「傳輸中的輸出已退化」，不修改譯文；觸發後中止請求交給既有重試機制。
"""
from __future__ import annotations

DEGRADATION_THRESHOLDS = {1: 48, 2: 28, 3: 16}
_TAIL = 256


def detect_stream_degradation(text: str) -> str | None:
    """檢查累積輸出的尾端是否落入週期 1/2/3 的重複循環。

    回傳描述字串（觸發）或 None（正常）。設計為串流中每累積一段呼叫一次；
    循環進行中時尾端必然對齊，無需全文掃描。
    """
    tail = text[-_TAIL:]
    n = len(tail)
    for period, threshold in DEGRADATION_THRESHOLDS.items():
        if n < period * threshold:
            continue
        unit = tail[-period:]
        if unit.isspace():
            continue
        if period > 1 and len(set(unit)) == 1:
            continue  # 可約化為更小週期，由 period=1 判定
        reps = 1
        pos = n - 2 * period
        while pos >= 0 and tail[pos : pos + period] == unit:
            reps += 1
            pos -= period
        if reps >= threshold:
            return f"period{period}:{unit!r}x{reps}"
    return None
