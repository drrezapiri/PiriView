# 57.3   Test geometry before interpreting a pair

Treat each volume as a lattice of physical points. Dimensions say how many centres exist. The origin places the first centre. The three directed steps combine orientation with spacing. Add i, j and k multiples of those steps to the origin. Matching array indices describe the same place only when the two mappings agree.

The reviewed rigid transform positions the overlay relative to CT. To sample it, locate a CT centre in space and map it back through that placement to a continuous overlay index. Interpolation estimates a value between neighbours. It cannot supply observations beyond coverage.

| Test with Thoracic | What to check before accepting |
|---|---|
| Signal | Identical dimensions, origin and directions. Compare bilateral borders on several slices. |
| Coarse | 49 × 41 × 57 at 2 mm. The first and last centres still match. Interior CT columns include points between overlay samples. |
| Partial | 97 × 81 × 33. First centre at S = −8 mm. CT image 25 meets overlay image 1. Earlier CT locations lack coverage. |
| Shift | Same geometry as Signal. Contents displaced by nine columns. Inspect the borders before accepting. |
| Review Signal | Reuses the stored correspondence. Confirm the original image identities. |

Stop if axes, subject, acquisition or landmarks disagree, if a reference is missing or if there is no useful overlap. Return to the import preview. A pair that loads can still be unsuitable. For differences after masking see [valid samples](lungdomain.md).

[Deliberate displacement](lungshift.md) · [Grid conventions](grid.md) · [Partial coverage](coverage.md)
