# 29.2   Make intensity visible

**3D exercise 8 · Compare three presets.** Continue with Stage/Chest, Flow and Pair [prepared together](chest.md). Keep Pair unchecked, the face, clip and crop off and the fused volume hidden.

1. On **CT** tick **Show CT volume**. Choose **CT mode → Composite**, **CT opacity** 35% and **CT quality → Balanced**. Set **Camera → Anterior**. Leave the camera still.
2. Change only **CT preset**, from **Soft tissue** to **Lung** to **Bone**. Expect a textured casing, a different emphasis on lower values, then an isolated dense bar.

![Figure 121. One simulated CT, three transfer functions. The bar survives Bone because it contains much higher values than the surrounding casing.](../assets/manual/z-presets.png)

**Behind the image.** For each output pixel a ray samples the volume in depth. In Composite the preset maps each sample to a colour and opacity. Contributions accumulate along the ray. A black background or a hidden low value does not imply a missing voxel.

| Preset | Examples from its opacity curve before the global multiplier |
|---|---|
| Soft tissue | 0 at −200, 0.06 at 20, 0.18 at 80, 0.50 at 300 |
| Lung | 0 at −900, 0.025 at −750, 0.08 at −500, 0.32 at 300 |
| Bone | 0 at 100, 0.05 at 250, 0.30 at 500, 0.75 at 1000 |

The curves interpolate between fixed knots. There is no CT threshold editor. If everything disappears, return to Soft tissue and [check opacity](density.md). CT controls can act on a reviewed generic image too. The preset cannot establish HU.
