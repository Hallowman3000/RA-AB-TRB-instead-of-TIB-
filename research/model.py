"""TRB-v1 causal filter and calibration. See reports/model.md."""
import argparse
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
import re
from statistics import median

STATES = range(3)
LOG_CONSTANT = math.log(8 / (3 * math.pi * math.sqrt(5)))


def finite(x):
    return type(x) in (float, int) and -1.7976931348623157e308 <= x <= 1.7976931348623157e308


def require(ok, message):
    if not ok:
        raise ValueError(message)


def triple(row):
    return isinstance(row, list) and len(row) == 3


def validate(a):
    keys = {'version', 'cutoff_ms', 'alpha', 'child_alpha', 'beta', 'child_beta',
            'parent', 'children', 'starts'}
    require(isinstance(a, dict) and keys <= a.keys() <= keys | {'diagnostics'}, 'model fields')
    version = a['version']
    require(isinstance(version, str) and re.fullmatch(r'trb-v1-[a-zA-Z0-9._-]{1,64}', version),
            'model version')
    cutoff = a['cutoff_ms']
    if cutoff is None:
        require(version == 'trb-v1-illustrative' and 'diagnostics' not in a, 'missing cutoff')
    else:
        require(type(cutoff) is int and 0 < cutoff < 2**63 and version != 'trb-v1-illustrative',
                'invalid cutoff')
        d = a.get('diagnostics')
        require(isinstance(d, dict) and d.get('status') == 'ok'
                and d.get('last_ms') == cutoff, 'fit status or cutoff')
    for key in ('alpha', 'child_alpha'):
        require(finite(a[key]) and 0 < a[key] < 1/3, key)
    for key in ('beta', 'child_beta'):
        require(finite(a[key]) and a[key] > 0, key)
    require(triple(a['children']) and triple(a['starts']), 'parent count')
    for start in a['starts']:
        require(triple(start) and all(finite(x) and 0 < x <= 1 for x in start)
                and abs(sum(start)-1) <= 1e-12, 'start probabilities')
    for matrix in [a['parent'], *a['children']]:
        require(triple(matrix), 'emission matrix')
        for row in matrix:
            require(isinstance(row, list) and len(row) == 4 and all(map(finite, row))
                    and row[1] > 0 and row[3] > 0, 'location or scale')
    json.dumps(a, allow_nan=False)
    return a


def load(path):
    return validate(json.loads(Path(path).read_text(encoding='utf8')))


def features(bar):
    require(all(map(finite, (bar.close, bar.open, bar.duration))) and
            min(bar.close, bar.open) > 0 and bar.duration >= 0, 'bar features')
    return math.log(bar.close / bar.open), math.log(max(0.001, bar.duration))


def student(x, mu, scale):
    # Compute the tail in log space when z**2 could overflow.
    delta = abs(x - mu)
    if delta == 0:
        return LOG_CONSTANT - math.log(scale)
    t = 2 * (math.log(delta) - math.log(scale)) - math.log(5)
    return LOG_CONSTANT - math.log(scale) - 3 * (max(t, 0) + math.log1p(math.exp(-abs(t))))


def emission(x, row):
    return student(x[0], *row[:2]) + student(x[1], *row[2:])


def predict(previous, alpha):
    m = len(previous)
    require(m and finite(alpha) and 0 < alpha < 1/m, 'alpha')
    return [(1 - m * alpha) * p + alpha for p in previous]


def normalize(scores):
    top = max(scores)
    require(all(map(math.isfinite, scores)), 'nonfinite log score')
    weights = [math.exp(s - top) for s in scores]
    total = sum(weights)
    return [w / total for w in weights], top + math.log(total)


def update(prior, log_likelihood, beta):
    require(finite(beta) and beta > 0, 'beta')
    return normalize([math.log(p) + beta * ll
                      for p, ll in zip(prior, log_likelihood, strict=True)])


class Model:
    def __init__(self, artifact, variant='combined'):
        require(variant in ('combined', 'coarse', 'child'), 'variant')
        self.a = deepcopy(validate(artifact))
        self.variant = variant
        self.macro = [1/3] * 3
        self._begin()

    def _begin(self):
        self.prior = predict(self.macro, self.a['alpha'])
        self.conditional = deepcopy(self.a['starts'])
        self.evidence = [0.] * 3
        self.first = True

    def push(self, bar):
        a = self.a
        require(bar.scale in ('fine', 'coarse'), 'bar scale')
        if a['cutoff_ms'] is not None:
            require(bar.start_ms > a['cutoff_ms'], 'overlaps training window')
        x = features(bar)
        final = bar.scale == 'coarse'
        if not final:
            for m in STATES:
                prior = self.conditional[m]
                if not self.first:
                    prior = predict(prior, a['child_alpha'])
                ll = [emission(x, row) for row in a['children'][m]]
                self.conditional[m], z = update(prior, ll, a['child_beta'])
                self.evidence[m] += z
            self.first = False

        scores = [math.log(p) + (0 if self.variant == 'coarse' else e)
                  for p, e in zip(self.prior, self.evidence)]
        provisional, _ = normalize(scores)
        child = [sum(provisional[m] * self.conditional[m][j] for m in STATES)
                 for j in STATES]
        if final:
            if self.variant != 'child':
                scores = [s + a['beta'] * emission(x, row)
                          for s, row in zip(scores, a['parent'])]
            self.macro, _ = normalize(scores)

        result = dict(macro=self.macro.copy(), provisional=provisional,
                      child=child, evidence=self.evidence.copy(), scores=scores, finalized=final)
        if final:
            self._begin()
        return result


def _student_fit(values, floor):
    """EM for a univariate t with known df and constrained scale."""
    mu = median(values)
    scale = max(floor, 1.38 * median(abs(x - mu) for x in values))
    for iteration in range(1, 301):
        weights = [6 / (5 + ((x - mu) / scale)**2) for x in values]
        new_mu = sum(w*x for w, x in zip(weights, values)) / sum(weights)
        new_scale = max(floor, math.sqrt(sum(w*(x-new_mu)**2
                                             for w, x in zip(weights, values)) / len(values)))
        if max(abs(new_scale - scale), abs(new_mu - mu)) <= 1e-7 * scale:
            return new_mu, new_scale, iteration
        mu, scale = new_mu, new_scale
    raise ValueError('t fit failed to converge in 300 steps')


def _threshold(rows):
    require(rows, 'no completed observations')
    return sorted(abs(x[0]) for x in rows)[(len(rows)-1)//3]


def _label(r, threshold):
    return 2 if abs(r) <= threshold else int(r < 0)


def _alpha(sequences, default):
    pairs = [(x, y) for seq in sequences for x, y in zip(seq, seq[1:])]
    changes = sum(x != y for x, y in pairs)
    raw = (changes / 2 + 10 * default) / (len(pairs) + 10)
    return min(raw, 1/3 - 1e-6), dict(transitions=len(pairs), switches=changes, unclipped=raw)


def fit(bars, cutoff_ms):
    """Train using completed intervals and a hard proxy labeling rule."""
    require(type(cutoff_ms) is int and cutoff_ms > 0, 'invalid training cutoff')
    intervals, pending = [], []
    last_key = (-1, -1)
    for bar in bars:
        require(bar.scale in ('coarse', 'fine'), 'bar scale')
        require(bar.start_ms <= bar.end_ms <= cutoff_ms, 'outside training window')
        key = (bar.end_seq, int(bar.scale == 'coarse'))
        require(key > last_key, 'bar sequence or same-tick ordering')
        last_key = key
        if bar.scale == 'fine':
            pending.append(features(bar))
        else:
            intervals.append((features(bar), pending))
            pending = []

    coarse = _threshold([p for p, _ in intervals])
    fine = _threshold([c for _, row in intervals for c in row])
    parents = [[] for _ in STATES]
    children = [[[] for _ in STATES] for _ in STATES]
    counts = [[1] * 3 for _ in STATES]
    outer, inner = [], []
    for p, row in intervals:
        m = _label(p[0], coarse)
        outer.append(m)
        parents[m].append(p)
        labels = []
        for x in row:
            j = _label(-x[0] if m == 1 else x[0], fine)
            children[m][j].append(x)
            labels.append(j)
        if labels:
            counts[m][labels[0]] += 1
            inner.append(labels)

    diagnostics = dict(status='ok', last_ms=cutoff_ms, discarded_tail=len(pending),
                       anchor='absolute-return lower tercile, invert Bear children',
                       coarse_threshold=coarse, fine_threshold=fine, groups={})

    def matrix(rows, prefix):
        result = []
        for index, group in enumerate(rows):
            name = f'{prefix}-{index}'
            require(len(group) >= 3, f'{name}: {len(group)} observations, need 3')
            r, sr, nr = _student_fit([x[0] for x in group], 1e-7)
            d, sd, nd = _student_fit([x[1] for x in group], 0.01)
            row = [r, sr, d, sd]
            diagnostics['groups'][name] = dict(n=len(group), iterations=[nr, nd],
                                                log_density=sum(emission(x, row) for x in group))
            result.append(row)
        return result

    alpha, diagnostics['parent_transition'] = _alpha([outer], .09)
    child_alpha, diagnostics['child_transition'] = _alpha(inner, .20)
    artifact = dict(cutoff_ms=cutoff_ms, alpha=alpha, beta=1., child_alpha=child_alpha,
                    child_beta=1., starts=[[n/sum(row) for n in row] for row in counts],
                    parent=matrix(parents, 'parent'), diagnostics=diagnostics,
                    children=[matrix(rows, f'child-{m}') for m, rows in enumerate(children)])
    digest = hashlib.sha256(json.dumps(artifact, sort_keys=True).encode()).hexdigest()
    artifact['version'] = f'trb-v1-{cutoff_ms}-{digest[:12]}'
    return validate(artifact)


def export(artifact, target):
    a = validate(artifact)

    def literal(x):
        if isinstance(x, list):
            return '{' + ', '.join(map(literal, x)) + '}'
        return repr(float(x))

    lines = ['// Generated by python -m research.model. Fixed t degrees of freedom = 5.',
             f'string ModelVersion = "{a["version"]}";',
             f'long CutoffMs = {a["cutoff_ms"] or 0};']
    for name, key in [('MacroAlpha', 'alpha'), ('ChildAlpha', 'child_alpha'),
                      ('MacroBeta', 'beta'), ('ChildBeta', 'child_beta'),
                      ('Parent[3][4]', 'parent'), ('Children[3][3][4]', 'children'),
                      ('Starts[3][3]', 'starts')]:
        lines.append(f'double {name} = {literal(a[key])};')
    Path(target).write_text('\n'.join(lines) + '\n', encoding='ascii')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="Export a frozen TRB-v1 model as an MQL5 header")
    parser.add_argument('artifact')
    parser.add_argument('target')
    args = parser.parse_args()
    export(load(args.artifact), args.target)
