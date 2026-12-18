# 28.2   Separate a hollow mask from an open cut

**3D exercise 4 · Look inside a closed shell.** Use Stage/Gradient with all five Shells labels. Set **All surfaces** and each **Surface opacity** to 100%. Turn off CT, fusion and heatmap. Start with both cut switches clear.

1. Choose **Anterior**. Expect only the outer blue object. Its 69,152 voxels form a thin wall. The shell encloses background and four other labels.
2. In **Cut plane** set **Base plane → Coronal** and **Base slice** to 49/97. Turn on **Clip all layers** without **Show cut face**. If the wall blocks the view, use **Flip side**. Look for an exposed rim and separate inner targets.

![Figure 116. The same shell from the front with clipping off and on. Removing the near half exposes the inside of the far wall.](../assets/manual/z-walls.png)

3. Switch **Source** to **Segmentation labels**. Set **Base plane → Axial**, 51/101. Choose **Selected segments only** and **Show cut face**. Rotate toward the exposed side. A solid label now has a flat coloured section. A truly empty cavity stays empty.

Clipping a boundary can expose an opening even in a completely filled mask. A cap draws the selected slice. It does not repair holes or add voxels. If unsure, inspect adjacent 2D labels before using [Fill holes](clean.md), which can change the mask.

[Adjust the face](faces.md) · [Inspect a real cavity](cavity.md)
