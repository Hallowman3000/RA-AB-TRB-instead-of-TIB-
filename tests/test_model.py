from copy import deepcopy
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from research.model import Model, export, features, fit, load, normalize, predict, student, update, validate

ROOT = Path(__file__).resolve().parents[1]
PRESET = load(ROOT / 'presets/model.json')


def observation(scale, x, seq):
    return SimpleNamespace(scale=scale, open=2000., close=2000.+x, duration=seq % 5,
                           start_ms=seq, end_ms=seq, end_seq=seq)


def training():
    rows = []
    for i, x in enumerate((1., -1., 0.) * 4):
        for j, y in enumerate((0.4, -0.4, 0.)):
            rows.append(observation('fine', y, 3*i+j+1))
        rows.append(observation('coarse', x, 3*i+3))
    return rows


class ModelTests(unittest.TestCase):
    def test_domain(self):
        for field in ('alpha', 'child_alpha', 'beta', 'child_beta'):
            for bad in [0, -1, math.inf, math.nan, True] + ([1/3, 1.134] if 'alpha' in field else []):
                with self.subTest(field=field, bad=bad), self.assertRaises(ValueError):
                    Model(dict(PRESET, **{field: bad}))
        Model(dict(PRESET, beta=3, child_beta=2))

    def test_hand(self):
        # prediction .52, .31, .17. Multiply by squared likelihoods 4,1,9.
        prior = predict([.6, .3, .1], .1)
        post, z = update(prior, [math.log(2), 0, math.log(3)], 2.)
        self.assertAlmostEqual(z, math.log(3.92))
        for p, raw in zip(post, (2.08, .31, 1.53)):
            self.assertAlmostEqual(p, raw/3.92)

    def test_extreme(self):
        self.assertEqual(normalize([1e200, 1e200, -1e200])[0], [.5, .5, 0])
        self.assertTrue(math.isfinite(student(1e290, 0, 1e-280)))
        self.assertEqual(features(observation('fine', 0, 5)), (0, math.log(.001)))

    def test_conditional(self):
        other = deepcopy(PRESET)
        for row in other['children'][0]:
            row[0] += .2
        a, b = Model(PRESET), Model(other)
        fine = observation('fine', .4, 1)
        coarse = observation('coarse', .1, 2)
        snapshot = a.push(fine)
        changed = b.push(fine)
        self.assertEqual(snapshot['macro'], changed['macro'])
        self.assertNotEqual(snapshot['provisional'], changed['provisional'])
        self.assertNotEqual(a.push(coarse)['macro'], b.push(coarse)['macro'])
        self.assertEqual(a.push(coarse)['evidence'], [0., 0., 0.])

    def test_calibration(self):
        bars = training()
        result = fit(bars, 36)
        self.assertEqual(result, fit(bars, 36))
        self.assertEqual(len(result['diagnostics']['groups']), 12)
        self.assertLess(result['children'][1][0][0], 0)
        self.assertGreater(result['children'][0][0][0], 0)
        m = Model(result)
        with self.assertRaises(ValueError):
            m.push(bars[-1])
        with self.assertRaises(ValueError):
            fit(bars, 35)
        with self.assertRaises(ValueError):
            fit(bars[:4], 36)
        with self.assertRaises(ValueError):
            validate(dict(result, cutoff_ms=35))
        with self.assertRaises(ValueError):
            validate(dict(result, starts=[[.5,.5,.5]]*3))
        with self.assertRaises(ValueError):
            validate(dict(result, version='trb-v1-"'))
        result['parent'][0][1] = 0
        self.assertEqual(sum(m.push(observation('fine', .3, 37))['macro']), 1)
        with self.assertRaises(ValueError):
            validate(result)

    def test_export(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'Parameters.mqh'
            export(PRESET, path)
            self.assertEqual(path.read_text(), (ROOT/'MQL5/Parameters.mqh').read_text())
            path = Path(tmp)/'trained.json'
            trained = fit(training(), 36)
            path.write_text(json.dumps(trained))
            self.assertEqual(load(path), trained)
