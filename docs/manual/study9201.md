# 92.1   Read HD100, HD95 and Surface Dice

**Batch exercise 18 · Measure a known displacement.** Use the Core pair in Case_004. Each cube is ten voxels wide. Prediction shifts two 1 mm columns.

1. Choose **Segmentation comparison**. Retain hd100_mm, hd95_mm and surface_dice under **Reported metrics**. In the label pair leave **Use run tolerance**.

2. Set **Surface Dice tolerance for this run** to 1 mm. Run and read **Per-case comparison**. Scroll horizontally if needed.

![Figure 310. The three surface columns and effective tolerance for the first five simulated cases.](../assets/manual/c-310.png)

**Check.** Case_004 reads HD100 = 2 mm, HD95 = 2 mm and Surface Dice = 0.66. Case_005 has the same 0.8 overlap Dice but a 4 mm displacement and Surface Dice 0.60. If the effective tolerance differs, inspect the pair override and start a fresh job.

A high overlap score can hide a locally displaced boundary. Conversely a generous tolerance can yield Surface Dice 1 even when overlap is imperfect. There is no universal tolerance for clinical acceptance.

[Surface definitions](study9202.md) · [Change tolerance](study9203.md)
