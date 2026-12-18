# 11.3   Project a slab of slices

A slab combines parallel samples at each display position. **MIP** takes the maximum, **MinIP** the minimum and **Average** the arithmetic mean of available samples. **Off** returns to the centre section. Projection collapses depth.

1. Select the axial Thorax view, image 33. Choose **Slab settings** beside the plane buttons. Set **Slab** to **MIP** and **Thickness** to **10.0 mm**. The allowed range is 0.1–1,000 mm.
2. Close the panel. Check the lower-right sample count. Compare all three modes without moving the centre. Inspect the first slice, then return to 33 and switch **Off**.

![Figure 36. The 10 mm MIP uses five axial planes on this grid. The image footer reports the actual count.](../assets/manual/slab.png)

## Calculate the count

Half of 10 mm is 5 mm. At 2 mm spacing there are two whole intervals on each side. The five offsets are −4, −2, 0, +2 and +4 mm. The centre-to-centre span is 8 mm. At the stack end only three planes remain. Check for **clipped** and hover over the readout for details. Small thickness changes can leave the count unchanged.

> **Check**   A bright structure on a MIP can lie away from the crosshair depth. Labels, locators and Sync use the centre plane. An ROI on this view evaluates the projected plane. Return to Off for depth checks or painting.

[Plane measurements](planeuse.md) · [Oblique sampling](tilt.md)
