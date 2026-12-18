# 98.3   Reimport and verify a case

Continue the [two-case export](study9801.md). Work in a new one-channel practice project to avoid the original source binding.

1. In case_001 choose the Signal NIfTI from images. Add the multiclass Reference and Prediction files from segmentations. Keep the _labels.json companions alongside. Exclude the four additional binary maps.

2. Use **Add source files…** if necessary. Check both **Primary reference** choices. Preview, confirm and **Add ready**. Open the saved case and inspect the box and Branch.

3. Check shape 36 × 28 × 20, spacing 1 × 1 × 2 mm and original physical origin. Use Statistics to count positions of value 1 in the two Core labels.

![Figure 333. The reimport draft groups both exported maps under the exported Signal image.](../assets/manual/c-333.png)

**Observed check.** The exported Signal samples and affine agreed with the original. The reloaded maps retained 1,000 and 900 Core voxels. Selecting a single binary prediction in place of its multiclass map would discard Branch from that comparison.

If names were omitted, follow the case manifest and integer dictionary. Do not expect the native case manifest to act as a training-pair import manifest.

[Import rules](study7805.md) · [Recalculate overlap](study9101.md)
