# 30.2   Window an image on the cut

**3D exercise 12 · Show an entire slice.** Use Stage/Chest, Flow and Pair with the [reviewed fusion](chest.md). Open Pair and hide its surface. Select the reviewed Fusion. Hide both volumes.

1. In **Cut plane** verify the Image source is Chest. Select **Axial**, 51/101, **Show cut face** and **Full image plane**. Choose **Superior**. Clear Clip all layers.
2. In **Fused image** toggle **Blend fused image on cut face**. Use Rainbow, range 0–86 and 50% opacity. Expect both simulated lungs in colour on a grayscale plane.

![Figure 127. The numerical pair and the resulting axial face. The overlay contributes more at higher values. Missing samples add no overlay.](../assets/manual/z-blend.png)

3. Compare **Selected segments only** with Pair checked and surface opacity zero. This restricts coverage to the selected mask. Full image plane keeps the available rectangle, including surrounding image. In label mode unselected areas can appear black.

**Image preset** acts on the face. Level and Width pairs are Soft Tissue 50/400, Lung −600/1500, Bone 300/2000, Liver 50/350, Brain 40/80 and Stroke 40/40. Use **Custom** and edit **Level** and **Width** directly, or restore **Source default**. Width starts at 1 or higher.

Changing Source resets tilt, crop and the fused selection. If colour disappears, reselect the recipe and check its base. [Fused volume](fusion3d.md)
