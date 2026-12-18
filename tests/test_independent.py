"""Independent, finite-path oracles. All observations here are synthetic."""

from itertools import product
from math import log, pi, sqrt
from pathlib import Path
from random import Random
from shutil import which
import subprocess
from tempfile import TemporaryDirectory
from unittest import skipUnless
from unittest import TestCase

from research.model import Model, load
from research.ticks import Bar, Config, Streams, Tick

ROOT = Path(__file__).resolve().parents[1]
STATES = range(3)


def density(row, bar):
    # t_5(x; mu,s) = 8/(3*pi*sqrt(5)*s) * (1+z^2/5)^(-3).
    def t5(x, mu, scale):
        z = (x - mu) / scale
        return 8 / (3 * pi * sqrt(5) * scale * (1 + z*z/5)**3)

    return (t5(log(bar.close / bar.open), *row[:2])
            * t5(log(max(.001, bar.duration)), *row[2:]))


def move(a, b, alpha):
    return 1 - 2*alpha if a == b else alpha


def enumerate_children(artifact, parent, observations):
    prior = artifact['starts'][parent]
    if not observations:
        return prior
    totals = [0., 0., 0.]
    for path in product(STATES, repeat=len(observations)):
        weight = prior[path[0]]
        for k, state in enumerate(path):
            if k:
                weight *= move(path[k-1], state, artifact['child_alpha'])
            weight *= density(artifact['children'][parent][state], observations[k])
        totals[path[-1]] += weight
    return totals


def normalize(weights):
    return [w / sum(weights) for w in weights]


class Independent(TestCase):
    def check_vector(self, actual, expected):
        self.assertEqual(len(actual), 3)
        for a, e in zip(actual, expected):
            self.assertAlmostEqual(a, e, places=10)

    def test_paths(self):
        art = load(ROOT / 'presets/model.json')
        art.update(beta=1.7, starts=[[.8, .1, .1], [.1, .6, .3], [.1, .2, .7]])
        model = Model(art)
        previous = [1/3]*3
        # Deliberately include a parent interval with no fine closes.
        for interval, n in enumerate((3, 0, 1, 2)):
            pred = [sum(previous[j] * move(j, i, art['alpha']) for j in STATES)
                    for i in STATES]
            fine = []
            for k in range(n + 1):
                final = k == n
                close = 2000. + (.35, -.3, .05, .41)[k]
                offset = 8*interval
                start = offset if final else offset + 2*k
                end = offset + 7 if final else start + 1
                dur = 7 if final else k % 2
                bar = Bar(scale='coarse' if final else 'fine', id=interval+1 if final else end,
                          start_seq=start+1, end_seq=end+1, start_ms=1000*start,
                          end_ms=1000*(start+dur), duration=dur, open=2000.,
                          high=max(2000., close), low=min(2000., close), close=close,
                          ticks=end-start+1, plus=(end-start+1)//2, minus=(end-start+1)//2,
                          threshold=(end-start+1)/2)
                if not final:
                    fine.append(bar)
                out = model.push(bar)
                self.assertEqual(out['finalized'], final)
                mass = [enumerate_children(art, i, fine) for i in STATES]
                provisional = [pred[i] * sum(mass[i]) for i in STATES]
                mixed = [sum(pred[i]*mass[i][j] for i in STATES) for j in STATES]
                self.check_vector(out['child'], normalize(mixed))
                self.check_vector(out['provisional'], normalize(provisional))
                self.check_vector(out['evidence'], [log(sum(row)) for row in mass])
                if final:
                    raw = [provisional[i] * density(art['parent'][i], bar)**art['beta']
                           for i in STATES]
                    self.check_vector(out['scores'], [log(x) for x in raw])
                    previous = normalize(raw)
                self.check_vector(out['macro'], previous)

    def test_ticks(self):
        # Random walk on an exactly representable lattice, duplicated timestamps.
        rng = Random(932)
        mids = [2000., 2000., 2000., 1999.]
        for _ in range(500):
            mids.append(mids[-1] + rng.choice([-.25, 0., .25]))
        streams = Streams(Config(8), Config(21))
        bars = [bar for i, x in enumerate(mids)
                for bar in streams.push(Tick(1000+i//5, x-.125, x+.125))]
        signs = []
        for x, y in zip(mids[2:], mids[3:]):
            signs.append(signs[-1] if x == y else int(y > x))
        for scale, length in [('fine', 8), ('coarse', 21)]:
            start, q = 0, .5
            completed = iter(b for b in bars if b.scale == scale)
            for stop in range(1, len(signs)+1):
                plus = sum(signs[start:stop])
                count = stop - start
                limit = length * max(q, 1-q)
                if max(plus, count-plus) < limit:
                    continue
                bar = next(completed)
                self.assertAlmostEqual(bar.threshold, limit, places=12)
                self.assertEqual((bar.start_seq, bar.end_seq, bar.plus, bar.minus),
                                 (start+4, stop+3, plus, count-plus))
                prices = mids[start+3:stop+3]
                self.assertEqual((bar.open, bar.high, bar.low, bar.close),
                                 (prices[0], max(prices), min(prices), prices[-1]))
                length = .95*length + .05*count
                q = .95*q + .05*(plus/count)
                start = stop
            self.assertIsNone(next(completed, None))

    @skipUnless(which("g++"), "g++ needed for portable header comparison")
    def test_header_parity(self):
        # Compile only the pure arithmetic header under a tiny C++ host.
        # No MT5 events, broker calls, or MQL compiler involved.
        header = (ROOT / 'MQL5/Bars.mqh').read_text()
        source = r"""
#include <cmath>
#include <iostream>
#include <iomanip>
#include <string>
using namespace std;
#define input
#define MathAbs abs
#define MathLog log
#define MathExp exp
#define MathIsValidNumber isfinite
#define MathMax max
#define MathMin min
#define ZeroMemory(x) x={}
#define Print(...)
#define PrintFormat(...)
#define StringFormat(...) ""
#include "Parameters.mqh"
""" + header.replace('double &a[]', 'double *a') + r"""
int main() {
    cout << setprecision(17);
    for (auto mode: {Reference, Bounded}) {
        FineMode = CoarseMode = mode;
        if (!InitializeModel()) return 1;
        for (int i=0; i<3000; ++i) {
            s.ms = 1000 + (i/4)*500;
            s.seq = i+1;
            s.sign = (i%9<5)? 1 : -1;
            s.mid = 2000 + (i+1)/9 * 0.125 + min((i+1)%9, 10-(i+1)%9) * 0.125;
            for (int j=0; j<2; ++j) {
                Builder &b = j ? s.coarse : s.fine;
                if (!Push(b,j)) continue;
                cout << s.seq << ' ' << j << ' ' << b.limit;
                for (double x:s.macro) cout << ' ' << x;
                for (double x:s.provisional) cout << ' ' << x;
                for (double x:s.mixed) cout << ' ' << x;
                cout << '\n';
            }
        }
    }
}
"""
        with TemporaryDirectory() as tmp:
            exe = Path(tmp) / 'header'
            subprocess.run(['g++', '-std=c++17', '-I', ROOT/'MQL5', '-x', 'c++',
                            '-', '-o', exe], check=True, input=source, text=True)
            emitted = iter(subprocess.check_output([exe], text=True).splitlines())
        for mode in ['reference', 'bounded']:
            streams = Streams(Config(32, mode=mode), Config(128, mode=mode, B=16))
            model = Model(load(ROOT / 'presets/model.json'))
            for i in range(3000):
                mid = 2000 + ((i+1)//9 + min((i+1)%9, 10-(i+1)%9))*.125
                # Sign sequence for this quote stream is +++++---- after anchor.
                if i == 0:
                    streams.push(Tick(999, mid-.25, mid))
                for bar in streams.push(Tick(1000+(i//4)*500, mid-.125, mid+.125)):
                    expected = model.push(bar)
                    values = list(map(float, next(emitted).split()))
                    self.assertEqual(values[:2], [i+1, int(bar.scale == 'coarse')])
                    self.assertAlmostEqual(values[2], bar.threshold, places=12)
                    for k, field in enumerate(('macro', 'provisional', 'child')):
                        self.check_vector(values[3+3*k:6+3*k], expected[field])
        self.assertIsNone(next(emitted, None))

    @skipUnless(which("g++"), "g++ needed for portable gate comparison")
    def test_gate_and_ownership(self):
        # Exercise actual gate/ownership predicates under controlled platform
        # responses. No request submission function enters this harness.
        execution = (ROOT / 'MQL5/Execution.mqh').read_text()
        source = r"""
#include <string>
#include <cassert>
using namespace std;
#define input
enum { MQL_TESTER, ACCOUNT_TRADE_MODE, ACCOUNT_LOGIN, TERMINAL_CONNECTED,
       POSITION_SYMBOL, POSITION_MAGIC, POSITION_IDENTIFIER, DEAL_TYPE,
       DEAL_MAGIC, DEAL_TYPE_BUY, DEAL_TYPE_SELL, ACCOUNT_TRADE_MODE_DEMO=0 };
bool tester, demo, connected=true, logged=true, selected=true, history=true;
string _Symbol="XAUUSD", symbol=_Symbol;
long magic=26041503, dealMagic=magic;
int MQLInfoInteger(int) {return tester;}
int AccountInfoInteger(int key) {return key==ACCOUNT_LOGIN ? logged : !demo;}
int TerminalInfoInteger(int) {return connected;}
bool PositionSelectByTicket(ulong) {return selected;}
string PositionGetString(int) {return symbol;}
long PositionGetInteger(int) {return magic;}
bool HistorySelectByPosition(ulong) {return history;}
int HistoryDealsTotal() {return 2;}
ulong HistoryDealGetTicket(int i) {return i+1;}
long HistoryDealGetInteger(ulong ticket, int k) {
    return k==DEAL_TYPE ? DEAL_TYPE_BUY : ticket==1 ? magic : dealMagic;
}
""" + execution[:execution.index('bool SettingsOK')] + (
            execution[execution.index('bool Own('):execution.index('bool Busy(')]
        ) + r"""
int main() {
    assert(Execution==DryRun && !DemoOptIn);
    for(int bits=0;bits<32;++bits) {
        tester=bits&1; demo=bits&2; connected=bits&4; logged=bits&8; DemoOptIn=bits&16;
        for (auto mode : {DryRun, TesterOnly, DemoOnly}) {
            Execution=mode;
            assert(CanSend()==(tester ? mode==TesterOnly :
                mode==DemoOnly && demo && connected && logged && DemoOptIn));
        }
    }
    for(bool h: {false,true}) {
        hedging=h;
        assert(Own(1));
        selected=false; assert(!Own(1)); selected=true;
        symbol="EURUSD"; assert(!Own(1)); symbol=_Symbol;
        magic++; assert(!Own(1)); magic--;
    }
    hedging=false;
    history=false; assert(!Own(1)); history=true;
    dealMagic++; assert(!Own(1));
}
"""
        with TemporaryDirectory() as tmp:
            exe = Path(tmp) / 'gates'
            subprocess.run(['g++', '-std=c++17', '-x', 'c++', '-', '-o', exe],
                           check=True, input=source, text=True)
            subprocess.run([exe], check=True)

    def test_forward_mutation(self):
        from research.walkforward import run, splits

        quotes = []
        rng = Random(937)
        mid = 2000.
        for i in range(18000):
            mid += rng.choice([-.25, .25, -.125, .125])
            quotes.append(Tick(1700000000000 + i//7 * 200, mid-.125, mid+.125))
        start, _ = splits(quotes)[0]
        self.assertLess(quotes[start-1].time_msc, quotes[start].time_msc)
        # Alter all prices in and after the first forward fold, without
        # perturbing the time or membership of the split.
        changed = quotes[:start] + [Tick(t.time_msc, t.bid+50, t.ask+50)
                                    for t in quotes[start:]]
        with TemporaryDirectory() as tmp:
            a, b = Path(tmp)/'a', Path(tmp)/'b'
            for data, folder in [(quotes, a), (changed, b)]:
                rows = run(data, folder)
                self.assertEqual([r['status'] for r in rows], ['ok', 'ok'])
                self.assertFalse((folder/'model-3.json').exists())
            self.assertEqual((a/'model-1.json').read_bytes(), (b/'model-1.json').read_bytes())
            self.assertNotEqual((a/'events-1.jsonl').read_bytes(), (b/'events-1.jsonl').read_bytes())
            self.assertNotEqual((a/'model-2.json').read_bytes(), (b/'model-2.json').read_bytes())
