# 75.3   Meet the twelve practice cases

Extract PiriView_Tutorial_Dataset.zip first. Keep **Batch/Cases** intact. This is a geometric phantom. The Signal at file indices x, y, z is case number + x + 2y + 10z, starting at index zero. Simulated CT equals twice Signal minus 850. The two masks are deterministic arrays. No engine produced these predictions.

| Case | What to look for |
|---|---|
| 001 | Core has 1,000 reference and 900 predicted voxels. |
| 002 and 003 | Large shifted box and tiny shifted box. |
| 004 and 005 | Same two-column shift. Column spacing doubles in 005. |
| 006, 007 and 008 | Empty reference Core, empty prediction Core, then both empty. Branch remains visible. |
| 009 | Two disjoint boxes. |
| 010 | Excess Core, missing Branch and extra value 9. |
| 011 | Smaller prediction named Focus with value 7. |
| 012 | Perfect match with unequal slice populations. |

**Checks.json** records Core counts, means, geometry, surfaces and overlap. Null means undefined. **Examples** contains native exports. Keep **Practice_errors** outside the import selection. Earlier checksum lists cover the corresponding subsets of the kit. SHA256SUMS_BATCH covers the twelve-case edition.

[Select files](study7701.md) · [Verify the arrays](study9706.md)
