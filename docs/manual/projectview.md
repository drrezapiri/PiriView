# 46.1   Recognize overlap in Projected CPR

**Exercise 11 · See what projection hides.** Use Tortuous.nii.gz with the same route as [Exercise 8](bends.md). Keep cell 1 as the original and a saved cross-section near 66.5 mm.

1. Select cell 2. Choose **Views → CPR → Projected → Show CPR**. Set 0°. Trace the cyan path. Look for the round section marker.
2. Change to 90°. The sideways excursions now lie largely in depth. Check the original before assuming the vessel is straight.
3. Click on an unambiguous visible portion to move the selected section. If a location cannot be mapped, wheel through the orthogonal view or rotate.

![Figure 180. Identical route viewed across two directions. An apparent straight line can hide substantial curvature.](../assets/manual/v-projected.png)

PiriView builds a ribbon through the path using its centre and two edges. It projects triangles onto a plane spanned by the starting tangent and transverse direction. Depth is along their perpendicular. The frontmost finite sample wins at an overlap, regardless of which sample is brightest.

The section is marked by a point with a name and distance. It is not a full cross-sectional outline. Use the actual section for a boundary. A profile can still be displayed because it uses the mask in physical space.

[Projection limits](hiddenv.md) · [Profile](diamgraph.md)
