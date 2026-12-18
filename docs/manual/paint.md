# 6.1   Create a segmentation and label

A segmentation stores labels on a grid. Make a separate one so the supplied Regions labelmap stays intact. The exercise marks the oval inside the bright posterior ring, just above **P**.

1. Select Thorax on axial image 33. Choose **Segmentation** on the right and set **Mode** to **Manual**.
2. Choose **+ New segmentation**. Enter **Practice** and confirm. Select the Practice parent in **Segment / visibility**.
3. Choose **+ New label**, type **Spine** and confirm. Select its row. Use **Segment color** below the list and choose a contrasting turquoise. Check that the visibility box is ticked and the label is unlocked.
4. Choose **Brush**. Change **Diameter** from the initial 10.0 mm to **14.0 mm**. Drag a short horizontal stroke inside the posterior oval. Release to commit the stroke.

![Figure 15. The turquoise stroke belongs to Practice. The two original coloured Regions labels remain separate.](../assets/manual/paint.png)

> **Tip**   A selected parent has no label to paint with. If Brush is unavailable, check the highlighted child row, active image, lock and permissions.

[Refine the stroke](erase.md) · [Save a copy](save.md)
