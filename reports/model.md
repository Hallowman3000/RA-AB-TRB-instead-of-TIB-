# TRB-v1 model contract

Use `presets/model.schema.json` for structure and `research.model.load` for runtime validation including finite numbers, strictly positive scales, start rows summing to one within 1e-12 and successful fit status with matching training cutoff. Null cutoff is reserved for the illustrative preset. Train using `python -m research.walkforward PATH`. To export a validated fold for a fresh build, run

```sh
python -m research.model outputs/folds/model-1.json MQL5/Parameters.mqh
```

This replaces the parameter header. Recompile, start after the inclusive cutoff with a fresh state and use the training stream settings. The offline exporter writes numeric arrays and a restricted version string. The EA needs no file parser. Restore the illustrative build with `python -m research.model presets/model.json MQL5/Parameters.mqh` before running the preset parity tests.

## Observations and inference

The columns of every emission row are location and scale of log closing/opening midpoint ratio, then location and scale of log elapsed seconds floored at 0.001 seconds before taking the logarithm. No percent conversion or standardization applies. Given a state, model these coordinates as independent Student-t variables with five degrees of freedom. Standard deviation equals scale times sqrt(5/3). For residual z in scale units the density is 8/(3π√5 scale) times (1 + z²/5) to power −3. Sum log densities across coordinates.

Parent order is Bull, Bear, Chop. Each parent indexes one child matrix and one start row in Impulse, Pullback, Stall order. Alpha is per off-diagonal transition. For three states the total exit probability is twice alpha. Each interval begins with one parent prediction. The first fine close uses the start rows directly. Later fine closes use a prediction from each corresponding conditional posterior. Each child log normalizer contributes once to the provisional parent log weights. A common child beta other than one gives an experimental tempered score in the event field `evidence`. Empty intervals contribute zero. The parent beta applies only to the coarse emission.

The mixed child output always uses the provisional weights immediately before any same-tick coarse emission. The coarse update publishes the finalized macro vector, then resets child state. The coarse-only variant omits child evidence in both provisional and final parent weights but retains children for strategy signals. The child-only variant omits the coarse emission while retaining the coarse update clock. Overlapping tick inputs make these sensitivity comparisons important. High combined confidence may reflect duplicated information.

## Calibration defaults and failure policy

Fit uses training-only proxy labels. It estimates individual Student-t densities with assigned labels. It does not maximize an unsupervised HHMM likelihood. For each scale separately, sort absolute log returns and take zero-based index floor((n−1)/3). Values at or below that threshold map to Chop or Stall. Remaining positive and negative returns map to Bull and Bear. In a Bull interval positive fine returns mean Impulse and negative ones Pullback. Bear reverses both. Chop uses the Bull ordering only as a fixed sign convention. Parent labels are available for training at the coarse close. No labels enter forward inference. Exclude unassigned trailing fine observations and record their count.

Estimate each coordinate by fixed-df Student-t EM from median and 1.38 times median absolute deviation. Scale floors of 1e-7 log return and 0.01 log seconds limit degeneracy on repeated quotes. Require at least three samples per group and convergence of both location and scale within 1e-7 times previous scale in 300 iterations. Report counts, iterations and within-group log densities. Small groups and floor-bound scales remain a research risk. Add one pseudocount per initial child state per parent. Fit each alpha by pooling label changes at that level, excluding child transitions across intervals. Divide the switch count by two and shrink toward the illustrative alpha with ten transition equivalents. Clip to 1/3 − 1e-6 above the allowed range. Diagnostics retain the unclipped estimate. Both betas remain fixed at one.

Artifact versions include the inclusive training boundary in milliseconds and a short SHA-256 identifier of the fitted values and diagnostics. The identifier is for provenance, without signature verification. Invalid fits raise errors for the walk-forward report and produce no candidate. Forward runs copy the parameters and reject bars starting on or before the cutoff. Smoothing and Viterbi are absent.
