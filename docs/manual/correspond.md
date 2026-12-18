# 51.1   Check the route against the label

**Exercise 22 · Check the same boundary three ways.** Use Focal.nii.gz and FocalMask.nii.gz. Start with the accepted [mask route](maskroute.md). Keep a coronal source visible.

1. Select the child **Lumen**. Turn on its visibility. In **Pathlines** select the route. Wait for **Inside linked segmentation**. Inspect the edges and path on several source slices.
2. Open **Straightened** with **Thin** and place a perpendicular section through the waist. Check both the overlay and the underlying image by toggling visibility. Repeat on **Stretched**.
3. Switch to a thick slab or **Projected**. The label layer disappears there. Switch back to Thin for the overlay. For an independent check select **Diameter profile** in the CPR cell.

![Figure 192. The selected mask on a thin Focal strip and the same mask around the guided proposal in the source. The strip uses the 96 mm reference path.](../assets/manual/v-layer.png)

The accepted path keeps the originating label’s identity. **Outside linked segmentation** indicates a discrepancy after editing. Check the original label, alignment and path. A rename alone need not break the link. Restoring a deleted name does not guarantee identity.

If an overlay fails, check visibility, the approved transform and the matching image. A selected label for the graph may differ from the original tracked label.

[Orthogonal editing](orthopaint.md) · [Graph sampling](diamgraph.md)
