# 69.1   Isolate one region at a time

**Lung exercise 20 · Measure unequal regions.** Use original Review Signal with Sides. Inspect orientation on Thoracic. The larger air space on screen left is marked R in the original axial view.

1. Choose **Masking → Mask Volumes…**. Select Sides, **Clear Selection**, then Right only. Turn cropping off and create Study Right. Generate at 20, without processing. Record both counts.
2. Reload the original Review Signal. Repeat with Left only as Study Left. Generate at 20. Do not select the previously masked right side as the new input.

![Figure 247. Two independent choices in the same source segmentation. Visibility in the viewer can differ from these check marks.](../assets/manual/l-regions.png)

3. Return to the original and select both codes. Compare Right 46,996, Left 33,076 and bilateral 80,072 classified positions. If the second result is empty, check you returned to the original pair.

The same procedure works for user-defined regional or lobe labels attached to the correct reference. You must supply and review these subdivisions. Selecting multiple labels forms one combined analysis. There is no automatic lobar partition or automatic table of separate lung percentages here.

[Check weighting](sideweight.md) · [Mask setup](lungmask.md)
