# 49.2   Choose the thickness deliberately

**Thickness** is total physical depth centred on the sheet. For 12 mm the ray extends 6 mm on either side. Each ray follows the sheet normal, which can vary with both row and column as the path twists. Changing physical angle changes the rays.

![Figure 188. The Average control exposes total depth, reset, readout and the exact entry field.](../assets/manual/v-depth.png)

Use 0.50–40.00 mm. The slider’s keyboard step is 0.5 mm and page step is 2 mm. The exact field accepts two decimal places and steps by 0.1 mm. **Automatic slab thickness** uses six times the smallest spacing, bounded to 2–12 mm. This gives 3 mm on Focal.

Spacing aims for no more than half a voxel along any source index direction. The grid includes both ends and the centre, up to 65 samples. The axis-aligned 12 mm example at 0.5 mm spacing uses 49 samples at 0.25 mm. A thicker slab can reach the limit and use larger steps.

Undefined normals or no valid samples can leave holes. Larger slabs cost more and can change which edge you choose. Measurements on a thick strip still follow its nominal central surface. The brightest or darkest contributor may be elsewhere. A segmentation-derived diameter remains independent of slab display.

[Orthogonal verification](calipers.md) · [Slabs on source views](slabs.md)
