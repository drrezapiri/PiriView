# 93.2   Trace an unavailable result

![Figure 315. The recorded pair rows show the difference between one absent foreground, two empty foregrounds and a disjoint pair.](../assets/manual/c-315.png)

Read case, pair and metric separately. A job that **succeeded** can contain unavailable metrics. Pair status both_present includes disjoint objects. reference_only gives TP = FP = 0 and FN = reference count. comparison_only gives TP = FN = 0 and FP = predicted count. both_empty_agreement gives the defined per-pair convention. **unavailable** means the comparison could not be established.

A one-sided empty surface yields one_surface_absent. Both empty gives both_empty_no_surfaces. A missing spatial relationship, numerical overflow or exceeded resource budget can prevent measurement even with two visible masks. A missing checkpoint can prevent the entire case result. Read the failure reason before classifying it.

**Correction.** For Case_010 report the extra structure separately. Check whether it is genuinely unannotated or a coding error. Only revise a verified mislabel. Preserve the original prediction for evaluation and document any reviewed version separately.

[Mapping](study9001.md) · [Summaries](study9303.md)
