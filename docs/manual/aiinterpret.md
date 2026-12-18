# 140.2   Distinguish a plateau from a failed fit

Consider three qualitative patterns before selecting a deployment. Compare like-for-like curves with the same units, sampling rule and evaluation mode.

**Training improves while validation deteriorates.** Possible overfitting. Inspect label consistency, repeated examinations, class balance and acquisition differences across partitions. A smooth training curve cannot exclude leakage or a mismatched validation task.

**Both remain poor.** Possible underfitting, incorrect channels, poor supervision or insufficient spatial context. Inspect reference overlays and the distribution of foreground cases before increasing the schedule. A cross-channel swap can preserve plausible dimensions while destroying the intended input.

**Both stabilize.** A plateau can indicate convergence under the selected objective. Compare classes separately. A dominant organ can conceal missed branches. Check how absent classes were handled. Record the curve and checkpoint selection rule without selecting a new rule on the independent test set.

**Sudden discontinuity.** Match the epoch to restart history. Two different attempts joined by filename order can resemble one uninterrupted curve. Preserve fold ID, attempt ID, timestamps and runtime version. If no epoch lines appear, return to [the log controls](ailogread.md) and check whether the worker is preparing inputs.

[Read a learning curve without overclaiming](ailearning.md) · [Read the Results table](airesults.md)
