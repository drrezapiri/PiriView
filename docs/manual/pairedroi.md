# 14.7   Read both layers of a fused ROI

**Compare two sources at the same locations.** Use the [Thorax and Signal fusion](fusion.md) with its original alignment. Choose **Ax 35/65**, **Slab Off** and no curtain. In Measure verify **Fusion · CT + overlay statistics**. Enable the [extra fields](appearance.md).

1. Choose **Circle ROI**. Start at displayed Row 122, Col 60. Drag about nine columns to the right without changing rows and release. Avoid an existing shape or hold Ctrl+Shift at the first press.
2. Separate the **CT** and **Overlay** headings. Check the units under each. This region samples Signal at positions on the Thorax plane. No brightness-weighted average of the two layers is used.

![Figure 57. One captured drag included 253 cells. CT mean 72.92 and overlay mean 6.24 use the same planar region. A few dark edge samples strongly affect the CT mean.](../assets/manual/two.png)

3. Compare the overlay maximum with the centre of Signal. Image 35 is 4 mm from the peak plane. At that location the synthetic field gives **8 − 4²/32 = 7.5**. The peak of 8 occurs on image 33. A slightly different circle can change the count and mean.
4. Change opacity while leaving the geometry alone. The values should remain unchanged. After a transform change, recheck correspondence and measure again.

The ordinary fused measurement target is the CT reference. Smart and Magnetic guidance use that reference plane. To grow directly on Signal, open Signal itself. If only CT values appear, check where the ROI was created. Missing overlap can leave fewer finite overlay samples.

[Check arithmetic](arithmetic.md) · [Save the exercise](roundtrip.md)
