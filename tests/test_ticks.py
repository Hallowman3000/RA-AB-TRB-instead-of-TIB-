import json
import pickle
import tempfile
import unittest
from pathlib import Path

from research.ticks import Config, Streams, Tick, diagnostics, ticks


def quotes(mids):
    return [Tick(i * 100, x - 0.25, x + 0.25) for i, x in enumerate(mids)]


def replay(streams, rows):
    return [bar for tick in rows for bar in streams.push(tick)]


class BarTests(unittest.TestCase):
    def test_reference_examples(self):
        path = Path(__file__).parent / "fixtures" / "trb.json"
        for case in json.loads(path.read_text()):
            with self.subTest(case=case["name"]):
                streams = Streams(Config(**case["config"]))
                bar, = replay(streams, quotes(case["midpoints"]))
                for key, value in case["expected"].items():
                    self.assertEqual(getattr(bar, key), value)
                self.assertEqual(bar.duration, (bar.ticks - 1) / 10)
                if "next" in case:
                    self.assertEqual(streams.fine.L, case["next"]["L"])
                    self.assertAlmostEqual(streams.fine.q, case["next"]["q"])
                    # Ties across a close retain the last positive sign.
                    tie = Tick(bar.end_ms, 102.75, 103.25)
                    self.assertEqual(replay(streams, [tie] * 5), [])
                    next_bar, = streams.push(tie)
                    self.assertAlmostEqual(next_bar.threshold, case["next"]["threshold"])
                    self.assertEqual(next_bar.plus, 6)
                    self.assertEqual(next_bar.duration, 0)

    def test_bounds(self):
        for L, q, floor, expected in [(2, .5, .5, 5), (100, .5, .5, 25),
                                      (20, 1, .5, 19), (20, .5, .8, 16)]:
            config = Config(L, q, mode="bounded", B=10, rho_min=floor)
            bars = replay(Streams(config, Config(L, q)), quotes(range(1, 52)))
            bounded, reference = [next(b for b in bars if b.scale == scale)
                                  for scale in ("fine", "coarse")]
            self.assertEqual(bounded.threshold, expected)
            self.assertEqual(bounded.ticks, expected)
            self.assertEqual(reference.threshold, L * max(q, 1-q))

    def test_config_rejections(self):
        for key, bad in dict(L=[0, -1, float("inf")], q=[1.1, -.1],
                             w_q=[0, 2], w_L=[0, 2], B=[0, -1, float("inf")],
                             rho_min=[.499, .951], mode=["typo"]).items():
            for value in bad + [float("nan")]:
                options = dict(L=1, mode="bounded")
                options[key] = value
                with self.assertRaises(ValueError):
                    Config(**options)

    def test_ties_crossings_and_checkpoint(self):
        rows = [Tick(123, x, x+2) for x in [100, 100, 99, 99, 99, 99, 99, 99]]
        def new():
            # Constant thresholds via w=1 and unidirectional ticks.
            return Streams(Config(4, w_L=1, w_q=1), Config(6, w_L=1, w_q=1))
        expected = replay(new(), rows)
        self.assertEqual([(b.scale, b.start_seq, b.end_seq) for b in expected], [
            ("fine", 3, 4), ("coarse", 3, 5), ("fine", 5, 6),
            ("fine", 7, 8), ("coarse", 6, 8)])
        for bar in expected:
            self.assertEqual(bar.minus, bar.ticks)
            self.assertEqual(bar.duration, 0)
        for i in range(len(rows)+1):
            streams = new()
            prior = replay(streams, rows[:i])
            resumed = pickle.loads(pickle.dumps(streams))
            self.assertEqual(prior + replay(resumed, rows[i:]), expected)

    def test_diagnostics(self):
        rows = quotes(range(1, 34))
        report = diagnostics(replay(Streams(Config(1), Config(1)), rows))
        self.assertIn("indistinguishable", report["flags"])
        self.assertIn("fine:collapsed", report["flags"])
        self.assertEqual(report["fine"]["closures_per_1000_signed_ticks"]["p50"], 1000)
        self.assertIn("inverted", diagnostics(replay(Streams(Config(10), Config(1)), rows))["flags"])
        self.assertIn("coarse:no_closures", diagnostics([])["flags"])


class FeedTests(unittest.TestCase):
    def test_csv(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "feed.csv"
            header = "time_msc,bid,ask\n"
            path.write_text(header + "2,1,2\n2,1,2\n2,2,3\n")
            self.assertEqual(list(ticks(path)), [Tick(2, 1, 2)] * 2 + [Tick(2, 2, 3)])
            for invalid in ("", "2,1,2\n1,1,2", "1,2,1", "1,nan,2", "1,1,inf",
                            "3.0,1,2", "-1,2,3", "3,0,1", "1,2", "1,2,3,4"):
                path.write_text(header + invalid)
                with self.assertRaises(ValueError):
                    list(ticks(path))

    def test_parquet(self):
        import pyarrow as pa
        import pyarrow.parquet as pq
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "feed.parquet"
            table = pa.table({"time_msc": [1, 2, 2, 2], "bid": [1, 1, 1, 2],
                              "ask": [2, 2, 2, 3]})
            pq.write_table(table, path, row_group_size=2)
            for batch in (1, 2, 3, 9):
                self.assertEqual(list(ticks(path, batch)), [Tick(1, 1, 2),
                                 Tick(2, 1, 2), Tick(2, 1, 2), Tick(2, 2, 3)])
