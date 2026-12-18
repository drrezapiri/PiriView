# 89.1   Set the direction of comparison

**Batch exercise 15 · Compare two saved maps.** Start with Case_001 checked in Signal study. Both Reference and Prediction must be saved. This prediction is a geometric simulation.

1. Choose **Statistics… → Statistics…**. Change **Analysis type** to **Segmentation comparison**. Verify the Case column.

2. In **Reference segmentation** select the file ending in Reference.nii.gz. In **Comparison segmentation** select Prediction.nii.gz. Check the names before clicking **Map labels…**.

3. For the main example keep only Core paired with Core. Enter Core in Cohort group. Accept. Choose **Surface Dice tolerance for this run** = 1 mm and leave all Reported metrics checked.

4. Choose **Run selected cases**. Open **Per-case comparison** below the job selector.

![Figure 304. The selectors are independent for every case. The completed study has a reviewed pair on each row.](../assets/manual/c-304.png)

**Check.** Case_001 Dice is 0.842105. Reversing the maps exchanges FP with FN and Precision with Recall on this common grid. If the pairing button is disabled choose two distinct saved segmentations. Changing a selector requires a fresh pairing review.

[Map several labels](study9001.md) · [Common geometry](study8902.md)
