# 9.6   Check a single reconstructed series

**Practice with Study/Second.** This folder contains a compressed CT series. Use it to check how PiriView groups and rescales images before importing a separate quantitative map.

1. Save your work. In an empty session choose **File → Open… → Add folder…** and select **Study/Second** only. Keep the row as **Image**.
2. Select the row. Confirm **Practice second** and 25 images. If you also see Base or Tracer, clear the list and select the subfolder.

![Figure 25. Selecting only Second groups the compressed slices into a single image series.](../assets/manual/singlemap.png)

3. Review the coordinates, prepare the preview and open the series. Choose **Ax**, image **13/25**, with **Slab** off. Inspect **Row 122, Col 60**.
4. Repeat with **Study/Base**. At the same position, Second exceeds Base by 640. Both series subtract 1,000 from the stored pixel. Changing the window leaves the difference unchanged.

## For a separate iodine map

Obtain the reconstructed scalar series from the scanner or workstation. Confirm the acquisition, grid and [units](lungscale.md). A CT series alone does not supply a separate map. Check the original values before choosing a cutoff.

[Compare the CT images](compare.md) · [Check a point](sampling.md) · [Review the overlay](mapreview.md)
