# 50.5   Outline an orthogonal cross-section

Select the Focal waist on the current orthogonal section. Open **Measurements**. Each ROI below produces a planar outline independent of Lumen. Finish one gesture before selecting the next tool.

| Tool | Place and review |
| --- | --- |
| Polygon ROI | Click around the boundary. Backspace removes the last vertex. Press Enter to close. |
| Freehand ROI | Hold the left button and trace the edge. Release to complete the loop. |
| Magnetic ROI | Place anchors near an edge. Wait for each guided arc. Choose Close Magnetic contour for review, then Apply reviewed ROI. |
| Smart ROI | Click an interior seed, check growth and choose Apply reviewed ROI. Cancel measurement gesture rejects a draft. |

**Magnetic ROI Settings** control edge source, attraction, smoothing and search margin. Use closer anchors at nearby boundaries. **Smart ROI Settings** control seed radius, tolerance from local variability, minimum tolerance and maximum area. Increase tolerance cautiously if growth stalls. **Restore ROI guidance defaults** resets the shared options.

Area uses the absolute sum of successive planar cross products divided by two. Perimeter adds the physical lengths of the closed sides. Try a triangle with 3 and 4 mm perpendicular sides. Its area is 6 mm² and perimeter 12 mm. Pixel intensity statistics within a trace answer a separate question.

Use the detailed [Magnetic controls](magnetic.md), [Smart settings](grow.md), [ROI arithmetic](arithmetic.md) and [boundary conversion](outlinev.md).
