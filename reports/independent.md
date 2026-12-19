# Independent verification

Run from the repository root with the project virtual environment and g++ on PATH.

```sh
.venv/bin/python -m unittest tests.test_independent -v
.venv/bin/python -m unittest discover -v
```

All five independent checks passed locally, including both g++ checks. They use only synthetic inputs. The full discovery run also passed in the virtual environment. The system interpreter lacked PyArrow. Without g++, unittest explicitly skips the two portable header checks.

| Check | Independent reference and result |
|---|---|
| test_ticks | Recounted sign prefixes directly on an exact-price lattice with repeated timestamps, leading ties and carried signs. Both reference streams agreed on threshold, first hit, side counts, sequence bounds and OHLC. |
| test_paths | Enumerated every latent child path in probability space using the normalized closed-form Student-t density with five degrees of freedom. Nonuniform starts, parent beta 1.7, an empty interval and zero duration exercise the adaptations to Sui Eq. (5) and Oelschläger and Adam §2.2. Child evidence, provisional and finalized beliefs, mixed child probabilities and final log scores agreed to ten decimal places. |
| test_header_parity | Executed the arithmetic from Bars.mqh and Parameters.mqh under a C++17 host with math, array and logging adapters. On 3,000 signed observations per mode, close order and indices matched Python exactly. Thresholds agreed to 12 decimal places and beliefs to ten. The harness supplies signs directly and compares indices after the anchor. |
| test_forward_mutation | Shifted every forward and subsequent quote by USD 50 on an 18,000-quote stream, keeping split membership fixed. The first fitted artifact remained byte-identical while the forward log changed. The next artifact changed once the altered quotes entered training. The reserved sixth remained unevaluated. |
| test_gate_and_ownership | Exercised CanSend and Own from Execution.mqh with controlled C++ platform stubs. All 96 execution mode and platform flag combinations matched the intended gate. Wrong symbol, wrong magic, unavailable tickets, missing netting history and a single foreign deal in otherwise matching netting history were rejected. No sending function was included. |

## Findings and limits

The portable comparison first found a bounded-mode disagreement. With the original coarse base of 64 offline and 16 in the EA, the EA closed a coarse bar at signed observation 68 sooner than the offline implementation. The integrated settings use 16 in both and the comparison now passes. The tick builder also groups the positive fraction before multiplying by its EWMA weight to match the EA's floating-point operation order.

Replay uses a causal forward pass. The training procedure assigns retrospective proxy labels only within completed training intervals, drops unfinished child tails and starts forward bars anew. This estimates parameters conditional on heuristic labels. Overlapping inputs may amplify confidence. Synthetic checks establish neither label quality nor predictive performance.

Source inspection found a single OrderSend call in SendChecked. The adapter rechecks account, quote, outstanding orders and ownership after OrderCheck. A different actor can still change account state between check and execution. The tester must also confirm which same-millisecond history rows are visible at each callback. A backlog updates model state, while execution considers only the latest current quote. Offline processing considers each quote.

No genuine broker tick file or native MT5 toolchain was available. These checks do not certify MQL compilation, tester history semantics, actual broker checks, fills or restart behavior in MT5. See [native verification](MT5_VALIDATION_PENDING.md) for outstanding steps. No account orders were submitted.
