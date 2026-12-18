# 32.6   Test what changes a measurement

**3D exercise 24 · Hold the count constant.** Use Lab/Field with original Truth. Start with **Statistics → Field → Segment(s) → Sphere → Whole volume**. Calculate Region positions and Volume. Keep the first run.

1. Open Truth in 3D. Show only Sphere. Remove the face and clipping. Compare Anterior at 100% opacity and Smoothing Off with Right at 30% and Strong.
2. Close 3D and repeat the same Statistics selection. Expect 2,047 positions × 2 mm³ = **4,094 mm³** in both runs. The reference render also checked exact equality of the label arrays after each capture.

![Figure 141. The same sampled sphere with different angle, smoothing and opacity. Highlights round off. The halo is a surface display effect.](../assets/manual/z-measure.png)

**Which surface?** Statistics uses [exposed voxel faces](surfacearea.md) for its area. Contouring at half height creates a different boundary. Smoothing moves points and simplification removes triangles. Neither the area of those triangles nor a projected silhouette supplies the voxel count.

**Which size?** A continuous sphere of radius 10 mm has volume about 4,189 mm³. The discrete mask approximates it on an anisotropic grid. Zoom, oblique interpolation, ray step and the output pixel count cannot restore unsampled detail.

If counts change, check the selected map, extent, filters and whether an edit was applied. A [real edit to Repair](comparevol.md) changes 15.420 mL to 15.580 mL. [Verify by array](verifylab.md)
