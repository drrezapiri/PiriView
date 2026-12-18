# 61.2   Compare full and cropped grids

**Lung exercise 9 · Reduce the array without losing the selected anatomy.** Continue [exercise 8](lungmask.md). Keep the full Study Signal for comparison.

1. Reload Review Signal. Select the same two Sides labels. Name the output Study Crop and leave **Crop to selected region** checked, its initial state.
2. Choose **Create** and compare the same physical axial plane at S = 0. Check dimensions in the exported images. Use Fit image to inspect the new field.

![Figure 216. Same label selection with cropping enabled. Check this box separately for each run.](../assets/manual/l-crop.png)

![Figure 217. Original, full masked and tightly cropped at the same physical level. Fitting the smaller field enlarges the anatomy on screen.](../assets/manual/l-extent.png)

3. Expect 97 × 81 × 57 before cropping and 77 × 51 × 49 afterward. Both classify 80,072 centres at 20. If the count differs, check mask selection and the chosen source. Reload the full Study Signal for subsequent exercises.

[Why the coordinates survive](lungdomain.md) · [Regional selection](sides.md)
