# 14.5   Grow and review a Smart ROI

**Exercise 10 · Isolate the large focus.** Display Thorax alone in **Ax 33/65**, **Slab Off**. Enable the [extra fields](appearance.md). Use **Measure → Smart ROI**. This tool outlines a region in one plane. It does not train a model or create segmentation labels.

1. Open **ROI guidance settings**. Set **Seed radius (mm)** to 0, **Tolerance × SD** to 2, **Min. tolerance** to 25 and **Max. area (cm²)** to 25. Close the panel.
2. Click the centre of the larger focus at displayed **Row 122, Col 60**. Wait for **Review contour · Apply to keep**. Check the entire outline before accepting.

![Figure 55. A zero-radius seed uses a single sample. The minimum tolerance therefore controls the interval.](../assets/manual/options.png)

3. Choose **Apply reviewed ROI** or press **Enter**. Check the new list row. Use **Esc** instead to discard a draft. Do not count a visible preview as saved work.

![Figure 56. The plus control extends a target. The applied region on the right contains 305 pixels. The values are synthetic.](../assets/manual/growth.png)

**Check independently.** Count label 1 on slice index 32 of the untouched Regions file. Its 305 samples in Thorax range from 82 to 106. Expect **305 mm²**, mean **94.51** and SD **7.18**. If the region is tiny, recheck the decimal field, source and position. If it spreads, cancel and check the settings before repeating.

[How growth works](grow.md) · [Preserve the result](roundtrip.md)
