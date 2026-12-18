# 65.2   Explain jumps and plateaus

Every position below a cutoff remains below a higher one on a fixed valid domain. The direct defect count is therefore nondecreasing. The increase from a to b counts exactly those x with a < x ≤ b.

![Figure 225. Calculated graph from the reference arrays. Horizontal length is PD% on a common 0–8% scale. Dark blue marks 20.](../assets/manual/l-cutoffs.png)

![Figure 226. Quick at 19.5, 20 and 20.5. Read the underlying counts before computing differences.](../assets/manual/l-jump.png)

Moving from 19.5 to 20 adds 504 tied samples. Moving another half unit adds 502. Between 25 and 30 there are no new observations. A plateau can be correct.

A processing step evaluates shape and neighbourhoods. Two islands may merge, a hole may close or the identity of the largest component may change. The raw cumulative count no longer predicts the output. Test the chosen sequence separately at every threshold of interest.

[Class boundary](ties.md) · [Processing order](orderlung.md) · [Scaled data](tenfold.md)
