# 67.8   Compare complete sequences

For each comparison begin at 7.130 mL, 4.452243% and five components. The final two change columns subtract this common original. A minus sign indicates loss. The denominator remains 160.144 mL.

| Sequence | Final mL | PD% | Δ mL | Δ points | Pieces |
|---|---|---|---|---|---|
| None | 7.130 | 4.4522 | 0 | 0 | 5 |
| Remove | 7.040 | 4.3960 | −0.090 | −0.0562 | 2 |
| Fill | 7.272 | 4.5409 | +0.142 | +0.0887 | 5 |
| Open, close | 5.528 | 3.4519 | −1.602 | −1.0003 | 5 |
| Close, open | 7.656 | 4.7807 | +0.526 | +0.3285 | 5 |
| Cleanup | 7.848 | 4.9006 | +0.718 | +0.4483 | 2 |

**Exact recipes.** All operations are True 3D. Remove means Remove small islands below 60 mm³. Fill means Fill holes with zero maximum. Open and close use 2 mm. Cleanup means remove, fill, close in that order. Component counts come from the reference label arrays.

![Figure 240. The original and the three-step result. Compare the high centre and the outer boundary separately.](../assets/manual/l-clean.png)

The multi-step package removes 45 low positions first, yet finishes with 359 more than the original. A package name alone cannot describe this effect. Preserve its ordered rows and parameter values.

[All runs](orderplot.md) · [Compare Statistics](lungcompare.md)
