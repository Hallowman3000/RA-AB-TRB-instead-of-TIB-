from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import unittest

from research.model import load
from research.replay import Replay, resume
from research.strategy import Book, Policy
from research.ticks import Tick, Config, Streams, diagnostics
from research.walkforward import run, splits


def synthetic(n):
    rng = Random(47)
    price = 200000
    for i in range(n):
        price += rng.choice([-5, -3, -1, 0, 2, 3, 4])
        yield Tick(1700000000000 + i//3*73, price/100, (price+12)/100)


class Integration(unittest.TestCase):
    def test_restart_prefix(self):
        quotes = list(synthetic(2500))
        model = load("presets/model.json")
        full = Replay(model)
        expected = [full.step(t) for t in quotes]
        part = Replay(model)
        k = 223
        self.assertEqual([part.step(t) for t in quotes[:k]], expected[:k])
        self.assertTrue(any(b for b, _ in expected[:k]))
        with TemporaryDirectory() as directory:
            path = Path(directory)/"state.pkl"
            part.save(path)
            feed = iter(quotes)
            restored = resume(path, feed)
            self.assertEqual([restored.step(t) for t in feed], expected[k:])
            self.assertEqual(full.digest, restored.digest)
            with self.assertRaises(ValueError):
                resume(path, iter(quotes[1:]))

    def test_execution(self):
        for d in [1, -1]:
            a = Book()
            signal = dict(macro=[.8, .1, .1] if d>0 else [.1, .8, .1], child=[.8, .1, .1])
            first = Tick(1, 2000, 2000.12)
            entry = a.step(1, first, signal)
            self.assertAlmostEqual(entry["price"], 2000.13 if d>0 else 1999.99)
            self.assertLessEqual(entry["volume"]*508, 50)
            with self.assertRaises(ValueError):
                a.step(1, first, signal)
            self.assertEqual(a.step(2, Tick(2, 1994, 2006), signal)["reason"], "stop")
            self.assertEqual(a.trades, 1)
            self.assertEqual(Book(Policy(risk=.00001)).step(1, first, signal)["reason"], "risk/margin")
            self.assertEqual(Book().step(1, Tick(2, 1994, 2006), signal)["reason"], "spread")

    def test_trailing_and_exit_precedence(self):
        signal = dict(macro=[.8, .1, .1], child=[.8, .1, .1])
        b = Book()
        b.step(1, Tick(1, 2000, 2000.10), signal)
        self.assertEqual(b.step(2, Tick(2, 2004, 2005))["stop"], 2002)
        self.assertEqual(b.step(3, Tick(3, 2003, 2004))["stop"], 2002)
        signal["child"] = [.1, .8, .1]
        self.assertEqual(b.step(4, Tick(4, 2003, 2004), signal)["reason"], "belief")
        self.assertEqual(b.side, 0)

    def test_splits_and_failure(self):
        q = list(synthetic(601))
        for start, _ in splits(q):
            self.assertLess(q[start-1].time_msc, q[start].time_msc)
        with TemporaryDirectory() as directory:
            out = Path(directory)/"failed"
            rows = run(q, out)
            self.assertEqual([r["status"] for r in rows], ["failed", "failed"])
            self.assertFalse(list(out.glob("model*")))

    def test_late_convergence(self):
        streams = Streams(Config(32, mode="bounded"), Config(128, mode="bounded"))
        bars = [bar for t in synthetic(30000) for bar in streams.push(t)]
        report = diagnostics(bars)
        self.assertIn("indistinguishable", report["flags"])
        self.assertGreaterEqual(report["longest_near_equal_blocks"], 3)

    def test_forward(self):
        q = list(synthetic(30000))
        with TemporaryDirectory() as directory:
            out = Path(directory)/"forward"
            rows = run(q, out, True)
            for i, row in enumerate(rows):
                self.assertEqual(row["status"], "ok", row.get("error"))
                artifact = load(out/f"model-{i+1}.json")
                self.assertLess(artifact["cutoff_ms"], row["result"]["first_ms"])
                self.assertEqual(set(row["result"]["variants"]), {"combined","coarse","child"})
                self.assertTrue(all(v["open_side"] == 0 for v in row["result"]["variants"].values()))
            self.assertTrue(rows[2]["holdout"])
