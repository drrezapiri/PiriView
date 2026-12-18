# 28.3   Smooth and simplify a surface

**3D exercise 5 · Keep thin tips recognizable.** Start with Stage/Gradient and Shells, Branch alone. Clear both cut switches, choose **Fit** and enlarge without clipping the tips. Leave the camera fixed.

1. In **Segments** set **Smoothing → Off**, **Reduce triangles → 0%**. Look for steps along the irregular arms.
2. Compare **Light**, **Medium** and **Strong**. Return to Medium and check whether narrow junctions still look distinct.
3. Set **Reduce triangles** to 80%. Inspect the end caps, then return to 0% and Off.

![Figure 117. Off, Medium and Medium with 80% reduction requested. The fine terraces soften. Check the end of the short forward arm.](../assets/manual/z-simplify.png)

| Control | What the renderer does |
|---|---|
| Smoothing | Windowed sinc smoothing in physical space. Light, Medium and Strong use 8, 16 and 28 iterations with pass bands 0.12, 0.08 and 0.04. |
| Reduce triangles | Requests 0–90% fewer triangles after smoothing. The reducer protects topology, avoids splitting and retains boundary vertices. The exact target can be missed. |

The reference render had 12,760 triangles before and after Medium, then 3,364 after reduction. These are renderer checks, not an on-screen counter. All views retained 10,196 labelled samples. Turn reduction down first if the mesh becomes angular. Smoothing can round points and shift [heatmap sampling sites](samples3d.md).

[Surface area](surfacearea.md) · [Rendering speed](quality3d.md)
