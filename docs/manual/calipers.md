# 50.1   Measure a reference and a waist

**Exercise 19 · Record two diameters.** Use Focal.nii.gz and FocalMask.nii.gz with the 96 mm trunk. Select a settled orthogonal cell. Use the same field, window, boundary convention and direction at both stations. Hide the label overlay.

1. Set the section to 24 mm. Choose **Measurements → Diameter line**. Drag across the centre from edge to edge. Check the new row and station.
2. Move to 48 mm and repeat. If the ruler is still checked, drag directly. Clicking the checked tool again disarms it.
3. Record the values before rounding. Rename the rows **Reference** and **Waist**. Recheck both against the source before calculating reductions.

![Figure 189. Reference and waist lines from the same geometry. The label reports 10.02 mm and 6.01 mm for the captured drags.](../assets/manual/v-lines.png)

A **Diameter line** is the Euclidean separation of the two physical endpoints in mm. It can be any chord. A line missing the centre will be short on a circle. The result is neither an automatic minimum nor a maximum.

**Path length** is the sum of distances between successive represented 3D points. Stations are distances from the first point. The path interval between 24 and 48 mm is 24 mm even when its endpoints are closer in space.

If the ruler is disabled, verify that the section belongs to the selected path and wait for reconstruction.

[Independent calculations](lossv.md) · [Section contour](outlinev.md)
