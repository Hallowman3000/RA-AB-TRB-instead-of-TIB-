"""Two causal Tick Runs Bar streams on one ordered XAUUSD quote feed.

Input must already be quote updates (MT5 COPY_TICKS_INFO equivalent). Every
valid row is eligible, including repeated prices and identical timestamps.
Never sort, deduplicate, impute, interpolate, or trim gaps. Invalid data
aborts replay so an incomplete export cannot silently change bar boundaries.
"""
import csv
from dataclasses import dataclass
from math import isfinite
from pathlib import Path

_FIELDS = ("time_msc", "bid", "ask")


@dataclass(frozen=True, slots=True)
class Tick:
    time_msc: int
    bid: float
    ask: float

    def __post_init__(self):
        if type(self.time_msc) is not int or not 0 <= self.time_msc < 2**63:
            raise ValueError("expected nonnegative integer Unix milliseconds")
        if not (0 < self.bid <= self.ask and isfinite(self.ask + self.bid)):
            raise ValueError("expected finite 0 < bid <= ask and finite midpoint")

    @property
    def mid(self):
        return (self.bid + self.ask) / 2


def _rows(path, batch_size):
    ext = path.suffix.lower()
    if ext == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source, strict=True)
            names = reader.fieldnames or []
            if any(names.count(key) != 1 for key in _FIELDS):
                raise ValueError("expected unique CSV fields time_msc,bid,ask")
            yield from reader
    elif ext == ".parquet":
        import pyarrow.parquet as pq

        with pq.ParquetFile(path) as source:
            if any(source.schema_arrow.names.count(key) != 1 for key in _FIELDS):
                raise ValueError("expected unique Parquet fields time_msc,bid,ask")
            for batch in source.iter_batches(batch_size=batch_size, columns=list(_FIELDS)):
                yield from batch.to_pylist()
    else:
        raise ValueError("expected a .csv or .parquet quote file")


def ticks(path, batch_size=65536):
    """Stream normalized quotes in file order. Record numbers exclude headers."""
    previous = -1
    for i, row in enumerate(_rows(Path(path), batch_size), 1):
        try:
            stamp = row["time_msc"]
            if isinstance(stamp, str) and stamp.isascii() and stamp.isdecimal():
                stamp = int(stamp)
            if None in row or any(isinstance(row[k], bool) for k in _FIELDS):
                raise ValueError("invalid quote fields")
            tick = Tick(stamp, float(row["bid"]), float(row["ask"]))
            if stamp < previous:
                raise ValueError("time_msc decreased")
        except (ValueError, TypeError, OverflowError) as err:
            raise ValueError(f"{path}, record {i}: {err}") from err
        previous = stamp
        yield tick
    if previous == -1:
        raise ValueError(f"{path}: no quote records")


@dataclass(frozen=True, slots=True)
class Config:
    L: float
    q: float = 0.5
    w_L: float = 0.05
    w_q: float = 0.05
    mode: str = "reference"
    B: float = 16
    rho_min: float = 0.5

    def __post_init__(self):
        if not (isfinite(self.L) and self.L > 0 and 0 <= self.q <= 1):
            raise ValueError("invalid L or q")
        if not (0 < self.w_L <= 1 and 0 < self.w_q <= 1):
            raise ValueError("EWMA weights must be in (0,1]")
        if self.mode not in ("reference", "bounded"):
            raise ValueError("unknown threshold mode")
        if self.mode == "bounded" and not (
            isfinite(self.B) and self.B > 0 and 0.5 <= self.rho_min <= 0.95
        ):
            raise ValueError("invalid bounded threshold parameters")

    def threshold(self, L, q):
        side = max(q, 1 - q)
        if self.mode == "reference":
            return L * side
        raw = L * max(self.rho_min, min(0.95, side))
        return max(0.5 * self.B, min(2.5 * self.B, raw))


@dataclass(frozen=True, slots=True)
class Bar:
    scale: str
    id: int
    start_seq: int
    end_seq: int
    start_ms: int
    end_ms: int
    open: float
    high: float
    low: float
    close: float
    duration: float
    ticks: int
    plus: int
    minus: int
    threshold: float


class Builder:
    """One scale. Update history only after publishing an immutable bar."""

    def __init__(self, scale, config):
        self.scale = scale
        self.config = config
        self.L, self.q = config.L, config.q
        self.plus = self.minus = self.completed = 0

    def push(self, seq, ms, mid, sign):
        if self.plus + self.minus == 0:
            self.threshold = self.config.threshold(self.L, self.q)
            self.start_seq, self.start_ms = seq, ms
            self.open = self.high = self.low = mid
        self.high = max(self.high, mid)
        self.low = min(self.low, mid)
        if sign > 0:
            self.plus += 1
        else:
            self.minus += 1
        if max(self.plus, self.minus) < self.threshold:
            return None

        self.completed += 1
        length = self.plus + self.minus
        bar = Bar(
            self.scale, self.completed, self.start_seq, seq, self.start_ms, ms,
            self.open, self.high, self.low, mid, (ms - self.start_ms) / 1000,
            length, self.plus, self.minus, self.threshold,
        )
        c = self.config
        self.L = (1 - c.w_L) * self.L + c.w_L * length
        self.q = (1 - c.w_q) * self.q + c.w_q * (self.plus / length)
        self.plus = self.minus = 0
        return bar


class Streams:
    """Checkpoint this object as a unit with the feed cursor and inference state."""

    def __init__(self, fine=Config(32), coarse=Config(128)):
        self.fine = Builder("fine", fine)
        self.coarse = Builder("coarse", coarse)
        self.seq = self.sign = 0
        self.last = None

    def push(self, tick):
        if self.last is not None:
            if tick.time_msc < self.last.time_msc:
                raise ValueError("time_msc decreased")
            if tick.mid != self.last.mid:
                self.sign = 1 if tick.mid > self.last.mid else -1
        self.last = tick
        self.seq += 1
        if not self.sign:
            return []
        closed = []
        for builder in (self.fine, self.coarse):
            bar = builder.push(self.seq, tick.time_msc, tick.mid, self.sign)
            if bar is not None:
                closed.append(bar)
        return closed


def _distribution(values):
    ordered = sorted(values)
    if not ordered:
        return {}
    # Nearest-rank empirical quantiles, no interpolation.
    return {f"p{p}": ordered[max(0, (p * len(ordered) - 1) // 100)]
            for p in (0, 5, 50, 95, 100)}


def diagnostics(bars):
    """Report completed bars only. Rate blocks share one signed tick horizon.

    Flag collapse at median length <= 2, inversion at more coarse closes.
    Flag near equality when three consecutive full 1024-tick blocks
    have rates within 10% of each other, or >= 8 closes match exactly on
    both scales (short streams). These are research warnings, not gates.
    """
    groups = {"fine": [], "coarse": []}
    for bar in bars:
        groups[bar.scale].append(bar)
    first = min((g[0].start_seq for g in groups.values() if g), default=1)
    last = max((g[-1].end_seq for g in groups.values() if g), default=0)
    horizon = last - first + 1
    sizes = [min(1024, horizon - i) for i in range(0, horizon, 1024)]
    flags = []
    result = {"flags": flags, "signed_ticks_through_last_close": horizon}
    counts = {}
    for scale, group in groups.items():
        blocks = [0] * len(sizes)
        for b in group:
            blocks[(b.end_seq - first) // 1024] += 1
        counts[scale] = blocks
        lengths = _distribution(b.ticks for b in group)
        result[scale] = {
            "bars": len(group),
            "threshold": _distribution(b.threshold for b in group),
            "duration_seconds": _distribution(b.duration for b in group),
            "ticks": lengths,
            "closures_per_1000_signed_ticks": _distribution(
                1000 * n / size for n, size in zip(blocks, sizes)
            ),
        }
        if not group:
            flags.append(f"{scale}:no_closures")
        elif lengths["p50"] <= 2:
            flags.append(f"{scale}:collapsed")
    fine, coarse = groups["fine"], groups["coarse"]
    if len(coarse) > len(fine):
        flags.append("inverted")
    full = horizon // 1024
    streak = longest = 0
    for f, c in zip(counts["fine"][:full], counts["coarse"][:full]):
        streak = streak + 1 if 0 < 0.9 * max(f, c) <= min(f, c) else 0
        longest = max(longest, streak)
    result["longest_near_equal_blocks"] = longest
    if longest >= 3 or (
        len(fine) == len(coarse) >= 8
        and all(f.end_seq == c.end_seq for f, c in zip(fine, coarse))
    ):
        flags.append("indistinguishable")
    return result
