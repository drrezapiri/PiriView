# 26.1   Read a slice as part of a volume

Open the **Stage** folder of the tutorial ZIP. Keep Gradient and Shells together for the first exercises. Use Chest, Flow and Pair in a separate session later. These invented objects share a grid for convenience. They belong to different examples.

![Figure 109. The same axial plane before and after showing the Shells labels. The bright right edge belongs to Gradient. The blue ring belongs to the segmentation.](../assets/manual/z-slice.png)

**Image.** Each of the 101 slices holds 121 × 97 intensity samples. Each voxel occupies 1 × 1 × 1 mm. The centre of column zero has value 0. Step one file column to the right in this axial view and add 1. Column 120 has value 120 at every depth. There are no calibrated intensity units.

**Mask.** Each location in Shells stores one integer. Zero is background. Codes 1–5 identify Shell, Pearl, Oval, Branch and Beads. A dot in one slice can be a cross-section of a much longer branch. Scroll through several slices before counting separate objects.

**Physical space.** The image origin, directions and spacing place those samples in space. In the [Lab case](lab.md) slices are 2 mm apart. A ten-slice span there covers twice the thickness of ten slices here. The renderer uses the physical geometry.

[Open the case](firstscene.md) · [Check alignment](preview.md)
