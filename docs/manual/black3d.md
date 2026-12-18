# 36.3   Recover a missing or misleading layer

**Black even in the test scene.** Check [desktop graphics](graphics.md). A message beginning **3D graphics failed or rendered an empty image** warrants a driver and session check. A visible cube on an otherwise empty patient view can instead signal a valid render with no visible objects.

1. Choose **Fit**. Clear **Clip all layers**, **Show cut face** and crop. Disable Heatmap, CT and the fused volume. Tick one known nonempty label. Set All surfaces and its Surface opacity to 100%.
2. If a surface appears, restore one layer at a time. If a shell hides the target, clear its tick or lower only its opacity. A cavity needs an adjacent-slice check. For fusion alone start with one visible volume in Composite.
3. For an invisible volume check opacity, source range, preset and finite coverage. In MinIP low exterior samples can dominate. For a blank heatmap choose Uniform, restore a meaningful span and verify the source overlaps the mask.
4. For unexpected colours return Heatmap to Off, check segment swatches and hide the face blend. Grey patches can indicate missing samples. If the surface is correct but the overlay shifts, review the transform in 2D before continuing.

**3D change was not applied** means the requested settings did not take effect. Check the restored controls and read the rest of the message. **Masked CT and overlay exceed the simultaneous display memory budget** calls for fewer concurrent volumes. For a visible image texture limit, try a smaller derived source. For a heatmap limit use Automatic.

**Poor response.** Release sliders, let the final redraw finish and hide unnecessary layers. Use Interactive for ray sampling. Reduce mesh complexity or grid size separately. If the child is stuck, close it from the main palette. [Quality](quality3d.md) · [Memory](capacity.md)
