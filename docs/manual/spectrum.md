# 31.1   Colour the branch by position

**3D exercise 15 · Predict the colours before rendering.** Use Stage/Gradient and Shells in Anterior. Show Pearl, Oval, Branch and Beads at full opacity. Hide Shell, the cut face, clipping, CT and the fused volume. Set smoothing Off and reduction 0%.

1. In **Heatmap → Source** choose Gradient. Set **Display → Surface**, **Heatmap minimum** 0, **Heatmap maximum** 120 and **Heatmap colormap → Rainbow**. Enable **Show quantitative legend**.
2. Locate the centre of the branch. Its file column is about 60. Expect a middle colour there. Pearl occupies columns 22–48 and Oval 69–99. Their surfaces should fall on opposite sides of the middle of the scale.

![Figure 130. Geometry comes from Shells. The colour and the intensity legend come from Gradient. Shading still models the surface.](../assets/manual/z-spectrum.png)

3. Orbit to the back. The two targets trade screen positions but keep their colour families. If the branch is still gold, check Source and whether the active map has any ticked labels.

Choose **Off — solid segment colors** to restore the stored colours. If the source list is unavailable, the map needs reviewed image geometry or a compatible fusion. A fusion-only scene has no mask to colour.

[How points are sampled](samples3d.md) · [Change only the range](colourspan.md)
