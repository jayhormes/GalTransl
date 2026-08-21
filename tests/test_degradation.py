from __future__ import annotations

import unittest

from GalTransl.Degradation import detect_stream_degradation


class DegradationTests(unittest.TestCase):
    def test_legit_corpus_maxima_do_not_trip(self) -> None:
        # biniku 語料實測合法上限：～×20、めり×12、ずっ…×6
        self.assertIsNone(detect_stream_degradation("「" + "～" * 20 + "っ！！」"))
        self.assertIsNone(detect_stream_degradation("めり" * 12 + "っ…。"))
        self.assertIsNone(detect_stream_degradation("ずっ…" * 6 + "。"))
        self.assertIsNone(detect_stream_degradation("拓也は部屋を出た。\n香織さんが微笑んだ。"))
        self.assertIsNone(detect_stream_degradation(""))

    def test_runaway_loops_trip(self) -> None:
        self.assertIsNotNone(detect_stream_degradation("正常前文" + "あ" * 60))
        self.assertIsNotNone(detect_stream_degradation("正常前文" + "はぁ" * 40))
        self.assertIsNotNone(detect_stream_degradation("正常前文" + "ずっ…" * 20))

    def test_whitespace_and_reducible_units_excluded(self) -> None:
        self.assertIsNone(detect_stream_degradation("行\n" if False else "字" + "\n" * 80))
        # 'ああ' 週期2 可約化為週期1：由週期1 閾值裁定（40 reps=80字 超過 48 → 觸發於週期1）
        out = detect_stream_degradation("字" + "あ" * 80)
        self.assertIsNotNone(out)
        self.assertTrue(out.startswith("period1"))

    def test_tail_alignment_mid_loop(self) -> None:
        # 循環進行中（尾端就是循環單位）任意截點都要能觸發
        text = "台詞正常開頭，" + "呻吟" * 30
        self.assertIsNotNone(detect_stream_degradation(text))
        self.assertIsNotNone(detect_stream_degradation(text + "呻"))  # 截在單位中間下一輪補齊
