# Verification record

All offline observations below use the synthetic seed-47 fixture in tests/test_integration.py. The README contains the commands. These results describe software behavior only.

| Stage | Outcome |
|---|---|
| Python 3.12, PyArrow 26.0.1, g++ | 24 tests passed, zero skipped or failed |
| CSV replay | 30,000 generated quotes, 20,000 timestamp ties, reference and bounded modes completed |
| Resume | Stopped at row 223 inside a timestamp group. Concatenated event logs matched uninterrupted output byte for byte. Changed prefixes rejected. |
| Calibration | All three synthetic windows fit and evaluated, including the synthetic holdout. Sparse-data test retained two failures and exported no model. |
| Parameter export | Regenerated illustrative header matched the checked-in header byte for byte |
| Native compile | Unrun, MetaEditor unavailable |
| Genuine replay and forward testing | Blocked by missing broker quotes. No market results inferred. |
| MT5 real ticks | Unrun, terminal and broker history unavailable |
| Demo | Unrun. No account orders submitted. |

## Sampling diagnostics

Each triple is p5 / p50 / p95. Rates use closures per 1,000 signed quotes across 1,024-quote blocks including a final partial block through the last close. Durations are measured before the logarithm floor.

| Mode and scale | Closes | Frozen threshold | Seconds | Rate |
|---|---:|---|---|---|
| Reference fine | 10,543 | 1.204 / 1.331 / 1.635 | 0 / 0 / 0.073 | 41.99 / 411.1 / 418 |
| Reference coarse | 557 | 7.756 / 26.58 / 60.73 | 0.292 / 1.095 / 2.701 | 8.789 / 12.7 / 64.45 |
| Bounded fine | 2,268 | 8 / 8 / 9.868 | 0.219 / 0.292 / 0.365 | 41.99 / 79.1 / 81.05 |
| Bounded coarse | 1,481 | 8 / 8 / 34.93 | 0.219 / 0.292 / 1.46 | 13.67 / 43.95 / 80.08 |

Reference fine sampling collapsed to a median of two quotes. At least half of those bars lasted zero milliseconds. In bounded mode both streams reached the same floor of eight. Thirteen successive full blocks had close rates within 10%. An aggregate rate alone missed that convergence. The regression test test_late_convergence covers it. Review the seeds, bounds and realized scale separation on training data before interpreting either model. The defaults remain research settings.

## Sensitivity on identical closes

The first three columns after mode show mean maximum finalized posterior. The last two show mean total variation distance from combined beliefs. These calculations use the illustrative model throughout.

| Mode | Combined | Coarse only | Child only | TV coarse | TV child |
|---|---:|---:|---:|---:|---:|
| Reference | 0.9858 | 0.8117 | 0.9694 | 0.1815 | 0.0209 |
| Bounded | 0.9334 | 0.8853 | 0.6388 | 0.0484 | 0.2958 |

The combined model was sharper in both runs. Removing child evidence had the larger effect in reference mode. Removing the coarse emission had the larger effect in bounded mode. Overlapping features and sampling collapse make it unsafe to infer accuracy from that confidence. No performance claims follow from synthetic fills.

See [independent checks](independent.md), [missing data](TICK_DATA_BLOCKED.md) and [native checklist](MT5_VALIDATION_PENDING.md).
