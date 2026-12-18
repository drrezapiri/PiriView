# 155.2   Design a complete research exercise

**Tutorial 32 · Plan a reproducible segmentation study.** Extract the cumulative ZIP. Use AI/START.txt, subjects.csv and the two AI cohorts. Keep Batch/Examples and AI/Design available for later demonstrations. You can complete the design, partition and interpretation exercises without training.

![Figure 487. Explanatory diagram. Preserve the decisions made at each stage as well as the final numbers.](../assets/manual/a-archive.png)

**Question.** How closely would a frozen model outline Core and the thinner Branch on unseen synthetic volumes? Define per-case Dice by class and a boundary tolerance before examining predictions. State how unavailable predictions and empty masks will be handled.

1. Open a few **Development** cases and their matching references. Confirm the geometry and the two classes. Keep HeldOut separate.
2. Make a new one-channel Batch project following [the twelve-case exercise](aipractice.md), this time with all 50 development cases.
3. Compare case IDs, saved checkpoint, orientation, voxel spacing and label coverage. Resolve duplicated or partial masks and preserve the original annotations.
4. Save the list of ten independent subjects separately. Confirm none appears in the published training Dataset or among related examinations.

[Return to the same experiment](aireopen.md) · [Prepare the five fits](aistudyfit.md)
