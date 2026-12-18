# 14.6   Adjust and extend a Smart ROI

## Understand the selection

The seed radius defines a physical disk around the clicked sample. The tool calculates the local mean and population SD of valid samples. The tolerance on either side of the mean is the larger of **Min. tolerance** and **Tolerance × SD** multiplied by that SD. The seed itself must qualify.

Growth follows qualifying neighbours sharing an edge, in four directions. Enclosed holes can fill. A bounded selection favours nearby accessible pixels. Interior pixels included when filling a hole may fall outside the seed interval. Always inspect the final contour.

| Setting | How to adjust it |
| --- | --- |
| Seed radius, 0–20 mm | Start near 1 mm. Reduce towards zero at a boundary to avoid mixing tissues. |
| Tolerance × SD, 0–10 | Default 2. Raise for more variation. A single sample has SD zero. |
| Min. tolerance, 0–1 billion | Default 1 in source units. Reduce it if the outline escapes. Window changes alone cannot narrow this range. |
| Max. area, 0.000001–1,000,000 cm² | Default 25 cm² equals 2,500 mm². This caps the combined selection. A whole pixel or filled hole may not fit. |

## Add another seed

1. While the preview is ready, or after clicking the saved Smart row to recall its original plane, choose **Smart ROI** and toggle **Add to ROI**. Confirm the named target. Keep the same source, plane and slab.
2. Click another interior point. Each seed samples its own neighbourhood. Wait for the union. Adjust settings during review to recompute the current proposal. Earlier included pixels remain. A limit warning can mean no new pixels fit.
3. Apply the reviewed result. Toggle **Add to ROI** off before starting a separate region. Use the contour editor for local changes. If growth touches itself or the boundary is too complex, reduce tolerance or use a manual polygon.

The tool supports up to 256 additional seeds. Guidance settings can carry forward. Restore defaults after practice.

[Repeat the numerical exercise](smart.md) · [Draw a polygon](shapes.md)
