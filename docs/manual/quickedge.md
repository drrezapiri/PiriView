# 64.2   Distinguish zero from unavailable

Quick checks the selected result’s origin, class identities, loaded fusion and grid. It reads current committed labels without sampling the scalar image again. Expand after an edit and wait for refresh. A dash means no usable answer yet.

| Condition | Interpretation |
|---|---|
| Defect empty, normal populated | 0.0% if both required labels still exist. |
| Normal empty, defect populated | 100.0%. Inspect the cutoff and units. |
| Both counts zero | “No classified perfusion volume.” The denominator is zero. |
| Missing or replaced label | Required identity cannot be verified. Restore the original or generate again. |
| Extra codes or background | Neither contributes to the two-class sum. A package can reject additional codes. |
| More than one result | Only the selected map counts. Never sum superimposed displays. |

Inside a single label map one integer occupies each position. Overlap between separate segmentations is possible and irrelevant to this calculation. A name change alone cannot make an unrelated map a perfusion result.

Generation excludes invalid positions. Later manual changes can remove eligible positions, replace one code with another or add positions elsewhere. Quick counts what is present. The original coverage is no longer guaranteed. A package reconstructs its domain separately.

If Quick differs from your calculation, verify identity, saved versus pending edits, both class counts and the selected extent before considering rounding.

[Example edit](lunglist.md) · [Statistics](lungstats.md) · [Complement reconstruction](lungops.md)
