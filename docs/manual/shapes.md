# 14.1   Choose and draw a region

A region of interest (ROI) is an outline on one plane. Use it for local intensity and area. In **Measure**, look for the shape icons after the ruler. Hover to check the tool name. On Thorax try image **31/65** with **Slab Off**.

- **Circle ROI**. Press at the centre, drag to the edge and release. A physical radius sets both axes. Resize with an edge handle.
- **Ellipse ROI**. Start at the centre and drag diagonally to set horizontal and vertical extents together. A purely horizontal drag can leave an unusably narrow ellipse. Adjust the boundary handles after release.

![Figure 51. Two different regions on the practice image. The axes are physical lengths. The area counts covered plane samples.](../assets/manual/shapes.png)

- **Polygon ROI**. Click at least three distinct corners around the boundary. **Backspace** removes the last point. **Enter** or double-click closes it. Avoid self-intersections.
- **Freehand ROI**. Hold the left button and trace a continuous path back near the start. Release to close. Zoom first for a small target. If the boundary is too rough, cancel or undo and use fewer, deliberate polygon vertices.

Use **Select / edit measurement** to reposition a region or drag an available handle. Inspect the label after release. Move away one slice and click the row to return. You have drawn a planar measurement. A segmentation stores labelled voxels across slices. Segmentation-based Statistics can summarize that labelled volume. The ROI area is not a volume estimate.

[Measure a square](square.md) · [Follow an edge](magnetic.md) · [Grow from a seed](smart.md)
