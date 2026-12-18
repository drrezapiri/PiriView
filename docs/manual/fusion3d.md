# 29.5   Blend a reviewed overlay

**3D exercise 10 · Separate the overlay from its base.** Use the [Chest, Flow and Pair project](chest.md). Open Pair with its tick clear. Keep clipping and the face off. Use Anterior.

1. Show Chest at 5% in Composite. On **Fused image** choose the reviewed pair in **Fusion**. Selecting it can change the base image and turn on **Show fused volume**. Check **Minimum** 0, **Maximum** 86, **Colormap → Rainbow** and **Opacity** 50%.
2. With both volumes visible use **Render mode → Composite**. Hide CT before trying **MIP (fused image only)**. Inspect the same silhouette from the side.

![Figure 125. Composite with the dense reference bar, then Flow alone in MIP. The minimum colour can appear in the projection background.](../assets/manual/z-fused.png)

3. Return to Composite. Clear Show fused volume. Choose **Cut plane → Full image plane**, show the face and try **Blend fused image on cut face**. The face blend is independent of volume visibility. To remove the overlay entirely in a segmentation scene choose **No fused overlay**.

For Composite the unshaded overlay opacity rises from zero at Minimum to the chosen fraction at Maximum. MIP uses a constant opacity for the projected maximum. Hot, Grayscale, Inverse Gray and Rainbow are available. Keep Minimum below Maximum or the fields revert. A different base may clear the crop and tilt.

If the recipe is absent, recheck its base and [alignment](paircare.md), close and reopen. Only reviewed compatible sources are offered. [Face blend](faceimage.md) · [Scalar sampling](samples3d.md)
