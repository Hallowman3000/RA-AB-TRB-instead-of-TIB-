"""Streaming, deterministic offline replay. Only resume trusted local snapshots."""
import argparse
from dataclasses import asdict
from hashlib import sha256
from itertools import islice
import json
from pathlib import Path
import pickle
from statistics import mean
import struct

from .ticks import Config, Streams, diagnostics, ticks
from .model import Model, load
from .strategy import Book, Policy


class Replay:
    def __init__(self, artifact, streams=None, policy=Policy()):
        self.streams = streams or Streams()
        self.models = {v: Model(artifact, v) for v in ("combined", "coarse", "child")}
        self.books = {v: Book(policy) for v in self.models}
        self.digest = bytes(32)
        self.version = artifact["version"]
        self.cutoff = artifact["cutoff_ms"]

    def step(self, tick, final=False):
        if self.cutoff is not None and tick.time_msc <= self.cutoff:
            raise ValueError("Use strictly post-training quotes only")
        self.digest = fingerprint(self.digest, tick)
        bars = self.streams.push(tick)
        header = dict(seq=self.streams.seq, time_msc=tick.time_msc, version=self.version)
        events, beliefs = [], {}
        for bar in bars:
            beliefs = {v: m.push(bar) for v, m in self.models.items()}
            events.append(dict(**header, type=bar.scale, bar=asdict(bar), beliefs=beliefs))
        actions = {v: b.step(self.streams.seq, tick, beliefs.get(v), final)
                   for v, b in self.books.items()}
        if bars or final or any(a["action"] == "close" for a in actions.values()):
            events.append(dict(**header, type="decision", bid=tick.bid, ask=tick.ask,
                               actions=actions))
        return bars, events

    def save(self, path):
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(pickle.dumps(self))
        tmp.replace(path)


def fingerprint(previous, tick):
    return sha256(previous + struct.pack(">qdd", tick.time_msc, tick.bid, tick.ask)).digest()


def resume(path, feed):
    state = pickle.loads(path.read_bytes())  # own trusted checkpoints only
    digest = bytes(32)
    for _ in range(state.streams.seq):
        tick = next(feed, None)
        if tick is None:
            raise ValueError("Truncated input prefix")
        digest = fingerprint(digest, tick)
    if digest != state.digest:
        raise ValueError("Changed input prefix")
    return state


def evaluate(state, feed, log=None, liquidate_at=None):
    bars, confidence = [], {v: [] for v in state.models}
    distances = {v: [] for v in ("coarse", "child")}
    n = ties = max_gap_ms = repeated = 0
    previous = None
    spread = 0.
    first = last = None
    for n, tick in enumerate(feed, 1):
        if first is None:
            first = tick.time_msc
        ties += tick.time_msc == last
        if last is not None:
            max_gap_ms = max(max_gap_ms, tick.time_msc-last)
        repeated += previous == tick
        previous = tick
        last = tick.time_msc
        spread += tick.ask - tick.bid
        closed, events = state.step(tick, n == liquidate_at)
        bars.extend(closed)
        for event in events:
            if log:
                print(json.dumps(event, allow_nan=False), file=log)
            if event["type"] == "coarse":
                posterior = {v: x["macro"] for v, x in event["beliefs"].items()}
                for v, p in posterior.items():
                    confidence[v].append(max(p))
                    if v in distances:
                        distances[v].append(sum(abs(a-b) for a, b in zip(p, posterior["combined"]))/2)
    if not n:
        raise ValueError("No new quotes")
    return dict(quotes=n, ties=ties, max_gap_ms=max_gap_ms,
                consecutive_duplicates=repeated, first_ms=first, last_ms=last, mean_spread=spread/n,
                bars=diagnostics(bars), version=state.version,
                policy=asdict(state.books["combined"].p),
                variants={v: dict(**book.stats(),
                                  mean_max=mean(confidence[v]) if confidence[v] else None,
                                  mean_tv_from_combined=mean(distances[v]) if distances.get(v) else None)
                          for v, book in state.books.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path")
    parser.add_argument("--model", default="presets/model.json")
    parser.add_argument("--out", type=Path, default=Path("outputs/replay"))
    parser.add_argument("--resume", type=Path, help="trusted local pickle; restores settings")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--mode", choices=["reference", "bounded"], default="reference")
    args = parser.parse_args()
    feed = iter(ticks(args.path))
    if args.resume:
        state = resume(args.resume, feed)
    else:
        streams = Streams(Config(32, mode=args.mode), Config(128, mode=args.mode))
        state = Replay(load(args.model), streams)
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out/"events.jsonl").open("x") as log:
        result = evaluate(state, islice(feed, args.limit), log)
    state.save(args.out/"state.pkl")
    (args.out/"summary.json").write_text(json.dumps(result, indent=2, allow_nan=False))
    print(json.dumps(result))


if __name__ == "__main__":
    main()
