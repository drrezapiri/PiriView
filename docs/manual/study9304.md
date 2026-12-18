# 93.4   Pool counts or give each case one vote?

Choose **Also calculate pooled / micro overlap (macro is always retained)** before starting. Per group PiriView sums available TP, FP and FN and derives the same overlap measures from those totals. Both-empty counts can enter as zeros. Pooled surfaces are unavailable. With no eligible data there is no pooled value.

![Figure 317. Pooled value belongs to the micro rows. A blank Mean on those rows is expected.](../assets/manual/c-317.png)

**Core example.** All 12 count triples were available. Totals were TP 5,749, FP 2,838 and FN 2,938. Pooled Dice is 11,498 / 17,274 = 0.665625. Compare macro 0.590008. Large masks contribute more positions. A voxel count here is not corrected for the different spacings.

**Mean per label** can mean averaging each group’s macro score once. This is an external choice. Averaging all pairs instead weights cases with more valid labels more heavily. For a physical-volume-weighted analysis, specify the volume used as weight and how empty references are handled. Report this separately from pooled counts.

[Inspect exclusions](study9305.md) · [Independent cohort](study9306.md)
