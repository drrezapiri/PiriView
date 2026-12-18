# 31.4   See inside the selected labels

**3D exercise 17 · Compare the interior with the surface.** Return to Stage/Gradient with Shells 2–5, Rainbow 0–120 and an unobstructed Anterior view.

1. Switch **Display** from **Surface** to **Volume**. Choose **Original resolution**, **Volume opacity** 35% and **Opacity curve → Linear ramp**. The mesh disappears. Look for dimmer beads at the low end.
2. Change only the curve to **Uniform**. Check the low-valued Pearl again. Uniform gives every supported sample the same opacity factor, irrespective of intensity.

![Figure 132. Linear ramp and Uniform on the same grid. The colour scale stays fixed. Rays through a thick object still encounter more samples.](../assets/manual/z-opacity.png)

3. Select **Surface + Volume**. In Segments lower **All surfaces** to 25% to see past the shell of each label. If the interior remains hard to see, return to Volume alone. Change one opacity at a time.

The volume builder visits selected mask voxel centres. Coincident grids use source indexing. Different grids require mapped trilinear samples. The display texture uses nearest sampling without surface lighting. Selected finite zeros and negative values are valid. Absent coverage stays transparent. A ramp can make a supported low value transparent too.

A volumetric heatmap forces simultaneous volumes to Composite. It shares the CT crop and the common clip. Turn off other layers to check which one accounts for a colour. [Design a curve](curve3d.md) · [Inspect resolution](texture.md)
