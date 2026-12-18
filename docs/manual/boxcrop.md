# 30.4   Limit the volume with a crop box

**3D exercise 14 · Remove half the context.** Return to [Chest and Pair](tissue.md) in Anterior, Soft tissue, 35%, with the surface hidden. Disable clipping. Use the same view as before.

1. Tick **Crop → Crop CT volume only**. Leave Y and Z at 0–100%. Under **Crop X min/max** set the upper value to 50%. Half the casing disappears.
2. Toggle **Show crop handles in 3D**. Drag a box face and release to commit. Hide handles to inspect the edge. Numeric input remains available for a sheared source where drag handles are unavailable.

![Figure 129. The box runs along native image axes. A camera turn will move the retained half on screen without changing the bounds.](../assets/manual/z-box.png)

3. Click **Reset CT crop** to restore the full bounds. Clear the crop checkbox to disable cropping. Turn Pair back on. Check that the entire segmentation remains.

Each lower percentage must stay below its upper partner. Otherwise the fields revert. The box permits moving faces, with no free rotation or whole-box translation. Handles require a supported grid and visible target volume.

With a volumetric heatmap the label changes to **Crop CT and heatmap volumes**. The box needs the associated image coordinates and leaves the fused overlay, surfaces and cut face independent. To cut all layers use [clipping](faces.md). This display crop differs from creating a [cropped dataset](masklab.md).
