# 51.3   Read the equivalent diameter graph

Select FocalMask’s **Lumen**. In the CPR cell click the small ruler **Show/Hide segmentation-derived diameter profile**. This per-cell control starts off. It works in all three modes. Wait for calculation and hover over the trace.

![Figure 193. The graph’s vertical scale follows path distance. Its horizontal scale is equivalent diameter. The waist falls near 48 mm.](../assets/manual/v-profile.png)

The tooltip shows the nearest sampled distance, **D_eq** and **A**. For the connected label section containing the path centre, A sums the areas cut out of native voxel cells. Neighbours in the section must share positive boundary length. A single corner touch cannot join islands. A branch attached at the plane can enlarge the area.

**Equivalent diameter** is 2 × √(A / π). This is the diameter of a circle of equal area. For 28.25 mm² the result is 5.9974 mm, displayed as 6.00 mm. A long narrow ellipse can have the same area and a very different minimum width.

Click the graph to reposition a selected matching saved section. If none exists, review **Create orthogonal view**. With several, select a row before dragging a marker. Esc cancels the drag. Use the tooltip to verify the exact sampled station.

[Identify gaps](profilegaps.md) · [Convert a boundary](outlinev.md)
