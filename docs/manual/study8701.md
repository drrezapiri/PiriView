# 87.1   Measure one numbered slice

**Batch exercise 13 · Locate one physical section.** Use Signal study, role image, Reference → Core and **Quantitative statistics**. Select Region positions and Mean.

1. Choose **Specified native slice**. For **Orientation** select **Axial · native mask planes**. Set **First slice (1-based)** to 9.

2. Choose **Run selected cases**. In the export locate Case_001, Scope Axial slice 9. Repeat with Case_005. Compare each native affine from Checks.json.

3. For a different cut select **Coronal · native mask rows** or **Sagittal · native mask columns**. Choose an index inside that dimension.

![Figure 298. Only the first index is needed for one slice. Use the mask’s own grid.](../assets/manual/c-298.png)

**Check.** Case_001 has 100 pixels. Mean Signal = 1 + 9.5 + 23 + 80 = 113.5. Axial index 8 has physical z = −8 + 8 × 2 = 8 mm. In Case_005 the same displayed slice is at −12 + 8 × 2 = 4 mm. Matching indices cannot establish matching anatomy.

An empty slice can give a valid count of zero with no mean. For unexpected emptiness, inspect the label, orientation and extent before changing the index.

[Ranges](study8702.md) · [Out-of-bounds demonstration](study8704.md)
