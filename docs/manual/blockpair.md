# 114.1   Choose a reference and a comparison

Check the three practice cases. Open [Batch Statistics](batchcalc.md). On Calculation set **Analysis type → Segmentation comparison**. The saved-mask selectors replace the intensity controls. Source channels, HU filters and slice ranges play no part in this calculation.

![Figure 380. Each case needs two distinct saved segmentations and an explicit label mapping.](../assets/manual/b-blankpair.png)

1. For A choose **RefA.nii.gz** as Reference and **TestA.nii.gz** as Comparison. Repeat with the matching letters for B and C. Scroll horizontally if the last column is hidden.
2. Open **Map labels…** on each row. Begin with A. Follow [pair review](blockmapping.md) and [the C exception](blockfocus.md).
3. Check direction before continuing. Substituting another map clears that case’s pairs. Review them again.

The reference defines positives and the overlap lattice. Use a defensible research reference. Setting a mask in this column does not establish its accuracy.

[Choose between palette and saved run settings](blockreuse.md) · [Confirm the proposed label matches](blockmapping.md)
