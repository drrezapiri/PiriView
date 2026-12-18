# 51.5   Convert the actual section boundary

Use FocalMask’s Lumen with a complete view of the 48 mm waist on the 96 mm trunk. Select the orthogonal cell. Open **Measurements → Use Segmentation Contour**.

1. Keep the plane and label selection unchanged while PiriView intersects the mask with this plane. One eligible region creates a **Segmentation contour** polygon directly.
2. With several regions, click inside the intended component. Esc cancels selection. Check that the selected region is the one containing the path before comparing to the graph.
3. Inspect the new measurement row. Toggle its visibility and compare it with the original overlay. Editing this polygon leaves the mask intact.

![Figure 195. The measurement list at the waist. The new polygon is independent of the two diameter lines.](../assets/manual/v-contour.png)

The raster contour gave **28.25 mm²** area and **26.00 mm** perimeter. The continuous 3 mm radius circle has circumference 18.85 mm. The outline follows the stair steps of labelled voxel cells. Perimeter is particularly sensitive to resolution.

Enlarge orthogonal FOV if a boundary is clipped. Check source coverage as well. A region with subtractive holes or more than 4,096 required vertices cannot be represented faithfully by this editable polygon. Do not silently fill holes to force agreement.

[Read profile area](diamgraph.md) · [Other ROI tools](roiartery.md)
