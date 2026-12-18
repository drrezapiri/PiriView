# 115.2   Calculate Dice and Jaccard by hand

Open **Per-case comparison**. Read the label columns before looking at the scores. Keep Marker separate. The final row in C may follow Marker.

![Figure 389. Overlap columns from the 1 mm run. C compares Block with Focus.](../assets/manual/b-individual.png)

A contains 320 reference positives. TestA has the same size, shifted by two columns. The intersection spans 8 × 8 × 4 = 256 positions. The two extra columns give 64 false positives. The two missed columns give 64 false negatives.

- **TP** counts both positive. **FP** counts comparison only. **FN** counts reference only.
- **Dice** = 2TP / (2TP + FP + FN) = 512 / 640 = 0.8.
- **Jaccard**, or **IoU**, = TP / (TP + FP + FN) = 256 / 384 ≈ 0.66667.

For nonempty union, Dice = 2 × IoU / (1 + IoU). Neither score rewards a large shared background. Equal volumes alone would have missed the displacement.

[Understand which voxels are compared](blocklattice.md) · [Distinguish excess from missed foreground](blockdirection.md)
