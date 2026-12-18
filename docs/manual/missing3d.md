# 32.4   Interpret excluded scalar samples

**3D exercise 22 · Check scalar coverage on a derived map.** Reopen [POST PROCESS 1](postscene.md). Show both labels at full opacity in Anterior. Hide the face, clipping, CT and the fused volume.

1. In **Heatmap → Source** choose the masked overlay from Paired lungs. Use **Surface**, Hot, 0–86 and **Show quantitative legend**. Confirm the legend refers to source values. Compare with the [solid colours](postscene.md).

![Figure 138. High Flow samples colour the outside. Grey rims occur where boundary sampling reaches excluded neighbouring positions.](../assets/manual/z-masked.png)

2. Switch Heatmap off to inspect the shapes again. To inspect the copied anatomical mask directly, close 3D and choose the map copied during [Mask Volume](masklab.md). Select its associated masked image as the face source. Check the cropped position against the uncropped image on 2D slices.

A crop changes the array origin and extent. The stored transform preserves physical positions. Exclusions in numerical layers use **NaN**. Finite zero remains data. A solid surface needs only the mask. Image faces omit uncovered pixels. Entirely missing scalar data can produce an empty layer.

For a partly covered image volume PiriView uses a separate nearest-sampled texture. Zero marks exclusion internally and finite values map to supported codes from 1 to 2. MinIP omits excluded positions. This encoding never rescales the saved source. A surface interpolation can fail at the boundary even when the last interior voxel is valid.

If no overlay appears, verify the masked fusion and reviewed base. [Temporary file errors](startfail.md) · [Compare positions](validity.md)
