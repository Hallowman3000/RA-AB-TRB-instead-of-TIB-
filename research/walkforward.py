"""Expanding training windows. No positions, labels or bar anchors cross splits."""
import argparse
from bisect import bisect_left
from datetime import datetime, timezone
import json
from pathlib import Path

from .model import fit
from .replay import Replay, evaluate
from .ticks import Streams, ticks


def date(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat(timespec="milliseconds")


def splits(quotes):
    times = [q.time_msc for q in quotes]
    if len(times) < 6:
        raise ValueError("Need at least six quotes")
    edges = [bisect_left(times, times[len(times)*i//6]) for i in (3, 4, 5)] + [len(times)]
    if not edges[0] or any(i >= j for i, j in zip(edges, edges[1:])):
        raise ValueError("Insufficient distinct timestamps at split boundaries")
    return list(zip(edges, edges[1:]))


def run(quotes, out, holdout=False):
    out.mkdir(parents=True, exist_ok=False)
    folds = []
    windows = splits(quotes)
    streams, bars, cursor = Streams(), [], 0
    for i, (start, end) in enumerate(windows):
        if i == 2 and not holdout:
            break
        while cursor < start:
            bars.extend(streams.push(quotes[cursor]))
            cursor += 1
        cutoff = quotes[start-1].time_msc
        record = dict(window=i+1, holdout=i==2, train_quotes=start,
                      train=[date(quotes[0].time_msc), date(cutoff)],
                      forward=[date(quotes[start].time_msc), date(quotes[end-1].time_msc)])
        try:
            artifact = fit(bars, cutoff)
        except (ValueError, ArithmeticError) as error:
            record.update(status="failed", error=str(error))
        else:
            (out/f"model-{i+1}.json").write_text(json.dumps(artifact, indent=2, allow_nan=False))
            with (out/f"events-{i+1}.jsonl").open("x") as log:
                result = evaluate(Replay(artifact), quotes[start:end], log, end-start)
            record.update(status="ok", result=result)
        folds.append(record)
        (out/"folds.json").write_text(json.dumps(folds, indent=2, allow_nan=False))
    return folds


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path")
    parser.add_argument("--out", type=Path, default=Path("outputs/folds"))
    parser.add_argument("--holdout", action="store_true", help="also evaluate reserved final sixth")
    args = parser.parse_args()
    folds = run(list(ticks(args.path)), args.out, args.holdout)
    for row in folds:
        print(row["window"], row["status"], row.get("error", ""))
    if any(row["status"] != "ok" for row in folds):
        raise SystemExit(1)
