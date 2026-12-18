# 62.1   Choose an exact cutoff

**Lung exercise 10 · Set a reproducible value.** Start on the uncropped Study Signal from [exercise 8](lungmask.md). Select the large fused view at Ax 29.

1. Expand **Segmentation → Threshold**. Wait for “Measuring eligible Overlay values…” to finish. The endpoints are the minimum and maximum across the eligible 3D samples, here −5 and 58. The cutoff initializes to the minimum.
2. Drag the slider, then type 20 in **Cutoff** and confirm the entry. Use the numeric field to set an exact repeatable value. Check the accepted number after leaving the field.
3. Enable **Preview**. Look for yellow on the selected slice. Click another image and check which view is active.

![Figure 220. The controls at 20 and a visible yellow phase. This preview has no saved label identity.](../assets/manual/l-cutoff.png)

The slider maps a million intervals onto the measured range. The number field allows 12 decimal places. Its arrow step is the span divided by 1,000, with a minimum step of 0.000000000001. Range labels use nine significant digits. Hover over each for more precision. Constant data give no useful sweep.

If the limits are unexpected, check Signal versus Thoracic, the Tenfold example, the mask and coverage. Reload the exact masked fusion if range calculation was cancelled.

[Preview timing](yellow.md) · [Ties and special values](ties.md)
