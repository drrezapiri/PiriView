# 28.1   Read the boundary of a mask

A binary mask answers one question at each voxel centre. Does this position belong to the chosen label? PiriView builds a separate surface from each selected label. The shaded pixels on screen describe the outside of that surface.

![Figure 115. Pearl alone and Beads alone, each fitted independently. One label can enclose several pieces. Relative sizes across these two frames are misleading.](../assets/manual/z-pieces.png)

**From grid to triangles.** Imagine walking from a centre with value 1 to an adjacent centre with value 0 in that binary mask. The surface crosses halfway. Flying Edges joins such crossings at level 0.5 into triangles. A one-voxel background border helps close objects touching the image edge. A closed end at a scan boundary cannot establish what lay beyond the scan.

The physical transform puts the corners of those triangles in millimetres. PiriView optionally smooths and simplifies the mesh, then computes surface directions for lighting. Fixed Phong lighting introduces highlights and shadows. A bright spot can move with the camera even when every underlying value stays constant.

**Check the example.** In [Shells](firstscene.md), tick only Pearl and choose Fit. Repeat with Beads. Pearl has 9,171 voxels. Beads has three disconnected components of 257 voxels each. Use [Elements](islands.md) to check components. The 3D ticks act on the whole label.

[Open a shell](hollow.md) · [Adjust the mesh](triangles.md)
