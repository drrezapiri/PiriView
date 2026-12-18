# 115.4   Interpret empty labels and missing results

A saved label can exist without positive voxels. Read the status and the measurement-specific tooltip. An absent mapping, an unavailable source and a mapped empty label describe different situations.

| Reference and comparison | Dice and IoU | Precision | Recall |
|---|---|---|---|
| Both empty | 1 by agreement | Undefined | Undefined |
| Reference only | 0 | Undefined | 0 |
| Comparison only | 0 | 0 | Undefined |
| Both present but disjoint | 0 | 0 | 0 |

An empty denominator gives no ratio. With one or both surfaces missing, HD100, HD95 and Surface Dice have no valid distance comparison. Keep the reason alongside the blank value.

**Both empty** is counted separately and excluded from foreground macro Dice and IoU. A valid zero count triple adds no voxels to pooled counts. If all eligible counts are zero, the both-empty overlap convention applies. If no valid triples exist the pooled result is unavailable.

Hover over a dash. It can mean the metric was unselected, was absent from an older calculation or failed a measurement requirement. A failed case has its own reason under Cases. Never replace all dashes with zero.

[Distinguish excess from missed foreground](blockdirection.md) · [Count physical surface samples](blockfaces.md)
