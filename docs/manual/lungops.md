# 67.1   Define the processing domain

**Lung exercise 17 · Compare one operation at a time.** Use uncropped Study Signal at 20, both sides, no manual edits or locks. For each trial create a new one-step [package](recipe.md). Return to the same original before every **Apply Package**. Use True 3D for the reference numbers.

1. The job recomputes valid anatomy and finite source coverage. It starts with defect code 1 inside that domain. Additional unsupported codes can block the job.
2. Each step processes a binary defect mask, clips changes to valid coverage and protects locked positions. A lock conflict can block publication. Growth cannot add classified volume outside valid coverage.
3. In the output all other eligible centres become Normal perfusion. Exclusions stay zero. A previously erased eligible position can therefore return as normal. Check the denominator again after edits.

| Extent | Neighbours and units |
|---|---|
| True 3D | Whole volume. Physical radii in mm. Component thresholds in mm³. |
| Every slice (2D) | Each section of the selected Plane independently. Use mm² for component thresholds. |
| Current slice | The active native section when applied. Turn Slab Off, use a matching source and record orientation and index. |
| All 3 planes | Fill holes only. Axial, then coronal, then sagittal passes use updated values. This differs from a 3D enclosure test. |

Radius, Sigma and size limits display two decimals. For a planar operation choose the correct plane where offered. A 2 mm coronal step through the stack spans one slice here. The same distance in an axial row covers two pixels. Unavailable geometry requires a compatible native view.

[Size](lungsize.md) · [Islands](lungpieces.md) · [All results](opcounts.md)
