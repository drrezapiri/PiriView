# 30.1   Control the face and the cut separately

**3D exercise 11 · Expose the section through the targets.** Open Stage/Gradient with Shells. Show all five labels at full opacity. Hide volumes and turn heatmaps off.

1. In **Cut plane → Source** choose **Segmentation labels**. Set **Base plane → Axial** and **Base slice** to 51/101. Try Coronal 49/97 and Sagittal 61/121, then return to Axial 51. Check the counter after every change.
2. Start with **Clip all layers** on and **Show cut face** off. Use **Flip side** to exchange the kept and discarded halves without moving the plane. Orbit to look through the opening.
3. Enable Show cut face with **Cut face → Selected segments only**. Check the orange, gold and turquoise cross-sections against the [original plane](stage.md).

![Figure 126. A coloured cap spans each selected object. Empty space between them remains open. The wall is thin around the rim.](../assets/manual/z-cap.png)

Show cut face draws an opaque plane even if clipping is off. Clip all layers cuts surfaces and displayed volumes even if the face is hidden. To recover whole objects clear both boxes. A transparent surface cannot make the face transparent.

[Window an image instead](faceimage.md) · [Tilt the section](tilt3d.md)
