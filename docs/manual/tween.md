# 16.5   Interpolate and inspect the result

Start with the two [Ball keys](keys.md) on Field. Their outlines guide a fill. Closing a key does not write voxels. Applying one key affects only its plane.

> **Stop before Replace**   **Replace between keys** also clears the active label outside the interpolated outlines throughout the key interval. Save a copy if another part of the same label crosses those slices.

1. Choose **Add** to fill the contours or **Remove** to erase only matching label voxels inside. Leave **Follow image edges** off for this first pass. Check locked regions and other labels before adding.
2. Choose **Apply interpolation**. Examine images 15 through 19 and check the adjacent planes. Four anchors on each outer slice produced 1,305 voxels in this example. Small changes in anchor placement can change the total.
3. Undo a poor fill. Edit a key or add a closer intermediate key where the boundary turns sharply. Reapply and check the entire interval.

![Figure 67. The filled intermediate plane on image 17. Look for an unexpected step between adjacent planes.](../assets/manual/keyresult.png)

The interpolation blends signed distances to the two boundaries between keyed planes and takes the inside of the resulting contour. There is no extrapolation past the keys. **Follow image edges** allows local boundary adjustment. **Maximum movement** defaults to 2 mm (0–10). Zero keeps shape-only interpolation. More freedom can pull a contour to the wrong edge. Keep keys separate from subsequent voxel corrections and review before reapplying.

[Check volume](runstats.md) · [Manual correction](trace.md)
