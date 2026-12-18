# Source audit and interpretation

## Scope of the evidence

The three uploaded PDFs matched their counterparts in [Research Papers](../Research%20Papers/) byte for byte by SHA-256. Page numbers below count from the first PDF page. The short keys also identify the sources in the [traceability register](source_traceability.md).

| Key | File | SHA-256 |
|---|---|---|
| T | TRB_AlphaBeta_HHMM_Technical_Reference.pdf | `97c819787d2db9261502fbfd19b0208745d14bb8d6741f22f432cff6e6393828` |
| S | 2504.01759v3.pdf | `e1cc04e386c663d440ba43dc8a2f0ff42083894fd395ef7bc2585134ed41efd5` |
| H | 2007.14874v1.pdf | `e02169c1339c87df800393904e1203012a651bccbc759c84c843594a001d558e` |

The user's specification controls the combined event, scoring and safety conventions. T summarizes López de Prado, *Advances in Financial Machine Learning*, §2.3.2.3 p. 31. Neither the book itself nor the screenshot cited as T [4] was supplied. The stopping rule was checked against T pp. 1–2. No proprietary parameters, performance estimates or behavioral equivalence can be inferred from the existing compiled demo. The audit uses the supplied papers and the new source.

## Counting and units

- An eligible observation represents a quote update with a valid two-sided price. Upstream exports should select bid/ask events, preserving every row in feed order, even equal quotes within one millisecond. Trade-only duplicates could otherwise inflate both counts. The first valid midpoint anchors the series. Initial ties have no sign. Later ties retain the established sign across bars. This measures inferred midpoint direction, which does not establish aggressor side or traded volume.
- In T §2 the positive and negative counts cover the entire open bar. For `+ - + - +` their maxima after each tick are 1, 1, 2, 2, 3. A threshold of 3 first closes at the fifth tick. A consecutive streak or absolute imbalance would both end at 1.
- T §5 checks the distinction between a fractional threshold and a tick count. Starting with length 8 and fraction 5/8, the seventh tick closes at 5 positives and 2 negatives. With both weights 1/4 the next length is 31/4 and the next fraction is 145/224. Their product is 4495/896 ≈ 5.01674107143. Rounding to 5 before comparison would close early. Keep full precision. The bounded variant in T §4 changes the sampling law and must be identified separately.
- Times are integer milliseconds. The two features are the natural log of the dimensionless midpoint close/open ratio and the natural log of elapsed seconds floored at 0.001. The second feature of a zero-duration bar is about −6.907755. Its recorded duration remains zero. Summing two univariate Student-t log densities assumes conditional independence given the state. The density parameter is scale, so with five degrees of freedom the standard deviation is scale times √(5/3). The choice of five degrees of freedom is a research default.

## Filter and hierarchy

S p. 1 Eq. (5) gives the powered likelihood update. The informal description of alpha as an exit probability is ambiguous. In S p. 2 Eqs. (8)–(9), each off-diagonal probability is alpha = h/(M−1). The diagonal is 1−h. Multiplying a normalized previous distribution by this matrix yields `(1−M·alpha)·previous + alpha` componentwise. Thus the three-state defaults 0.09 and 0.20 give total exit probabilities 0.18 and 0.40 per corresponding observation. At alpha = 1/M the prediction loses memory. Both endpoints are excluded by Eq. (5). The earlier 1.134 value fails the three-state constraint. A finite beta above one sharpens likelihood ratios and is permitted. Beta multiplies the emission log density alone.

T p. 5 points to H §3, which is an application to market indices. H §2.1 pp. 5–6 and Fig. 1 establish the parent-specific fine HMMs. H §2.2 p. 7 multiplies each predicted parent weight by its fine-chunk likelihood and coarse emission. The project restricts transitions to the symmetric Alpha-Beta form and uses parent-specific emission parameters and start distributions. Equal start distributions in a preset are permitted.

H describes chunks of a fixed size. Adaptive bars require a variable number of observations, sometimes zero. Assign an intact fine bar to the interval containing its closing sequence number. Fine goes first on simultaneous closes. On its first observation use each conditional start distribution directly. Thereafter predict once per additional fine observation. For each parent, add the log normalizer of each fine update. The product of these normalizers is the conditional chunk likelihood at child beta one. An empty product is one, so its log contribution is zero. A common child beta other than one gives an experimental score.

Within the interval, provisional weights normalize the predicted parent weights multiplied by accumulated fine evidence. Use those weights to mix conditional child beliefs. At coarse close, add the parent-beta-scaled coarse log emission to the log prediction and accumulated child term, then normalize. This avoids both a second prediction and a second application of beta to the child term. The user specifies provisional weights more precisely than the “current parent posterior” language in T §9. Only the final coarse update changes the macro gate. No retrospective state decoding is needed.

## Interpretation and limits

The same price movements can enter both emissions. A crossing fine bar can even share ticks with the previous coarse interval. H's conditional independence assumptions are therefore uncertain here. Compare combined, coarse-only and child-only parent confidence on aligned closes, with identical execution assumptions. Sharper beliefs alone do not demonstrate better calibration. Synthetic observations can test chronology and sensitivity but cannot establish genuine sampling rates, executable returns or risk.

Bull and Bear fix the direction for interpreting Impulse and Pullback. Impulse follows that direction, Pullback opposes it and Stall denotes relatively little directional movement. Chop supplies no directional entry on its own. These labels, the three states per level, choices of thresholds, filters, size limits, stops and trailing rules are project conventions. None of the papers establishes a profitable XAUUSD strategy. Execution evidence requires the broker's actual point, price grid, volume step, margin, stop and freeze constraints. Stop-based loss estimates cannot cap losses from gaps, slippage or rejected modifications.

## Calibration and execution choices

- The training procedure in `research/model.py` uses hard proxy labels. The lower tercile of absolute returns anchors Chop or Stall. Larger returns use their sign, with Bear child labels reversed. Under Chop the positive and negative child labels retain their ordinary sign convention. These training partitions have no independently observed truth labels. Conditional child fitting can use the completed parent for historical grouping because each forward evaluation starts strictly beyond its training cutoff. Live inference evaluates all candidate parents.
- Each group fits two separate fixed-df densities. Label-switch counts estimate shared symmetric transitions with regularization, and child starts use smoothed counts. Both betas stay at one in the fitted baseline. This estimates a constrained proxy model. H's full latent likelihood remains outside the fitting objective. A fit with very few observations or a scale at its floor needs particular scrutiny even if the optimizer converges.
- Walk-forward windows start with fresh price anchors, bar builders, filters and positions. The final quote of a window liquidates simulated exposure. This fixed-boundary evaluation differs from continuous replay, where an arbitrary end of input must leave state open for continuation. The reported mean maximum posterior measures confidence. Mean total variation distance from the combined filter measures sensitivity to dropping an evidence source.
- Offline replay makes a decision for each quote after processing any fine and coarse closes. In MT5, historical catch-up rows update the filter only. A signal can be acted on at the latest current quote after the close, using the interval's child mixture before reset. Missed or merged callbacks can therefore affect fills even if bar sequences agree. Demo checkpoints and broker position ownership require separate platform verification.
