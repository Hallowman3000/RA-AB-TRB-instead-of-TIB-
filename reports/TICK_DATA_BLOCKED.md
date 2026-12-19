# Broker replay blocked

From the checkout root, `.venv/bin/python -m research.replay data/XAUUSD.csv --out outputs/probe` raised `FileNotFoundError: [Errno 2] No such file or directory: 'data/XAUUSD.csv'`. No broker CSV or Parquet appeared in the workspace or uploads. Neither the EX5 demo nor the PDFs supply a quote history.

Place genuine chronological XAUUSD quote updates in ignored data/XAUUSD.csv. Use a comma header time_msc,bid,ask with integer Unix milliseconds and finite positive prices in USD per ounce, ask >= bid. Preserve every tied record in source order. Record broker, symbol suffix, export timezone conversion, gaps, duplicate policy and contract terms. Parquet with the same columns also works. From the checkout run

```sh
.venv/bin/python -m research.replay data/XAUUSD.csv --out outputs/broker
.venv/bin/python -m research.walkforward data/XAUUSD.csv --out outputs/broker-folds
```

Use fresh output directories. Review scale flags, fit diagnostics and feed quality before unlocking the holdout. Genuine bar statistics, fit quality, trade performance and real-tick execution remain unknown.
