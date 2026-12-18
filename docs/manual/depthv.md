# 49.1   Compare four depth settings

**Exercise 17 · Separate apparent continuity from lumen width.** Open Aorta.nii.gz. Use the vertical three-point trunk in [Exercise 7](manypaths.md), Straightened at 0°, automatic FOV, WL 170 and WW 420. Hide Lumen.

1. Select the CPR cell. Set **Views → CPR → Slab** to **Thin**. Locate the waist and the lower wall segment.
2. Choose **MIP**. Under **Advanced slab settings**, enter **12.00 mm** and confirm. Find the bright patch near 32 mm along the route.
3. Change only the mode to **MinIP**, then **Average**. Check the thickness remains 12 mm. Return to Thin before judging the edge.

![Figure 187. Thin, MIP, MinIP and Average from left to right. The path remains present through a region where MinIP suppresses the bright channel.](../assets/manual/v-slabs.png)

**Thin** samples the central surface. **MIP** keeps the highest finite value along each ray, so separate bright structures can merge. **MinIP** keeps the lowest. A ray that reaches dark background can erase the apparent lumen. **Average** sums finite values and divides by their count, reducing contrast when background dominates.

If Slab is absent, activate a Straightened or Stretched cell. Projected and orthogonal views use different geometry.

[Thickness and sampling](raysv.md) · [Read measurements](sheetmetrics.md)
