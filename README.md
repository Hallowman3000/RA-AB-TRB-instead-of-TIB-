# XAUUSD Tick Runs Bar Expert Advisor

Start with offline replay, then run the MetaTrader 5 Strategy Tester. [Gold.mq5](MQL5/Gold.mq5) is standalone with the three local headers. It uses no Python process, DLL or reference EX5. The [research preset](presets/research.set) defaults to dry run. The model is illustrative. No genuine market validation or native build is claimed.

## Reproduce offline

Use Python 3.12 from the repository root. PyArrow enables Parquet. Install g++ with C++17 support for the two portable header checks. CSV replay and fitting use the Python standard library.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -v
mkdir -p outputs
python -m tests.smoke > outputs/synthetic.csv
python -m research.replay outputs/synthetic.csv --out outputs/full
python -m research.replay outputs/synthetic.csv --mode bounded --out outputs/bounded
python -m research.replay outputs/synthetic.csv --limit 223 --out outputs/head
python -m research.replay outputs/synthetic.csv --resume outputs/head/state.pkl --out outputs/tail
cat outputs/head/events.jsonl outputs/tail/events.jsonl | cmp - outputs/full/events.jsonl
python -m research.walkforward outputs/synthetic.csv --out outputs/synthetic-folds --holdout
```

Choose fresh output paths for each run. Replay never submits orders. Continuous replay leaves positions open at EOF for continuation. Resume only **your own trusted local pickle** with the same code. Pickle can execute arbitrary code. Resume restores the model and settings, verifies the original file prefix by chained SHA-256 of normalized records and continues at the next row, even inside a timestamp tie. Supply the full file including the prefix. The snapshot includes both open builders, sign, last quote, cursor, EWMAs, conditional states and simulated books. Segment summaries cover new observations and whole bars closing in the segment, while accounts accumulate. Use uninterrupted replay for full-run distributions.

## Genuine data and calibration

Use an ordered export of quote updates equivalent to COPY_TICKS_INFO. CSV header `time_msc,bid,ask` or equivalent Parquet columns. Use Unix milliseconds, positive finite prices and ask ≥ bid. Remove trade-only records upstream. Preserve original order including duplicate records, ties and gaps. Invalid quotes or decreasing time abort the run. See [data requirements](reports/TICK_DATA_BLOCKED.md).

```sh
python -m research.replay data/XAUUSD.csv --out outputs/broker
python -m research.walkforward data/XAUUSD.csv --out outputs/folds
python -m research.model outputs/folds/model-1.json outputs/Parameters.mqh
```

Review folds.json and model diagnostics. The first half trains fold 1. Each subsequent sixth is a forward window after expanding training, with boundaries shifted left to keep timestamp groups intact. The last sixth is reserved by default. Once settings are fixed, repeat with a fresh output path and `--holdout` once. Data quality checks read the file, but reserved quotes never enter earlier fits. Every forward window starts flat with new anchors and fresh filters. No incomplete training bars or labels carry over. Liquidation takes precedence over new entries on the last quote. Failed fits remain in folds.json, create no model and cause nonzero CLI exit. There is no automatic model selection. Walk-forward holds all ticks in memory. Replay streams ticks and retains completed bars for summaries.

Use the [model contract](reports/model.md) and [schema](presets/model.schema.json) to review training and header export. Copy a validated generated header into an isolated EA build alongside the other sources. Keep the matching reference streams and use strictly post-cutoff quotes. For offline evaluation supply that forward-only file with `--model outputs/folds/model-1.json`. Keep the illustrative header for the checked-in parity tests.

## Events and decisions

Sequence numbers count eligible quotes starting at 1. The first midpoint anchors the series. Counting starts with the first change and continues across ties. Each builder counts all signs and closes on the first dominant count reaching its frozen threshold. The reference mode starts with L of 32 and 128, q of 0.5 and both EWMA weights of 0.05. Bounded mode uses B of 16 and a 0.5 side floor for both scales. Configure each independently in the EA or via Python Config.

Each events.jsonl line has seq, time_msc, version and type. Fine and coarse events contain bar records and all three variants' beliefs, evidence and log scores. A simultaneous close emits fine first. The fine bar belongs entirely to its closing interval. Decision events carry the executable quote and per-variant actions. Summary files include sampling flags and distributions, quote quality, posterior sensitivity and account measures. The EA writes its own journal format.

1. Check owned positions first. A missing or hit stop, held-direction macro below 0.45 or mixed Pullback at least 0.60 triggers exit. Belief decisions require a close. Hard stops and trailing checks remain active outside session and spread limits. Trail after 300 favorable points at 200 points distance, tightening only. Exit or adjustment blocks new entry on that tick.
2. After processing all closes on the tick, require a finalized Bull or Bear probability of at least 0.65 and mixed Impulse of at least 0.55. The last finalized macro persists between coarse closes. The child mixture uses provisional weights before the interval reset. Bull Impulse means up and Pullback down. Bear reverses these signs. Stall is small movement. Chop alone cannot trigger entry.
3. Default EA entry allows both directions, feed hours [0,24), at most 50 spread points, a 500-point stop and one leg. No conviction multiplier. Aggregate mark-to-stop loss is capped at 0.5% of equity using broker calculations, subject to execution gaps and costs. Volume rounds down. Insufficient minimum size or margin rejects entry. Netting requires exclusive ownership. Use unique magic values.
4. The offline book models one leg, USD 10,000, 100 ounces per lot, 0.01 point and lot step, 30:1 leverage, observed spread, USD 3.50 per side per lot and one adverse point per fill. Policy settings are explicit in research/strategy.py. Each variant receives identical costs and sizing. Stops fill at the available exit quote with slippage. Drawdown uses marked equity. Profit factor is null without losses. No swaps, latency, broker freezes or partial fills are simulated.

## Validation

- [Offline results](reports/verification.md) and [independent checks](reports/independent.md)
- [Source audit](reports/source_audit.md) and [rule-to-test mapping](reports/source_traceability.md)
- [Windows compilation and real-tick tester checklist](reports/MT5_VALIDATION_PENDING.md)

DryRun only logs intended actions. TesterOnly permits simulated requests in Strategy Tester. DemoOnly requires explicit opt-in and a verified demo connection. Real account submission is prohibited by the gate. A dry chart and an offline simulated account have different position state. Historical catch-up quotes update inference only in MT5. Only the latest current quote may trigger action. Validate tied callback visibility and execution separately before relying on any tester result.
