# 68.2   Change only the intensity source

Continue exercise 14. Check **Details…** for source and scope on each run. **Region positions** describes the region. Metrics based on valid sampled values can use fewer observations than the geometric count.

![Figure 243. Perfusion defect with the masked overlay. Mean 15.4509, population SD 3.5609.](../assets/manual/l-low.png)

![Figure 244. Normal perfusion on the same overlay. Mean 47.6506, population SD 6.7062.](../assets/manual/l-high.png)

1. Select the original defect again. Change Source to **Masked base** for the same study. Confirm the label selection, Whole volume and metrics. Run and open results.
2. Compare the new row. The region still contains 3,565 centres. Its mean now describes synthetic Thoracic.

![Figure 245. The anatomical source gives −740.1386 and population SD 8.9007 without changing the selected volume.](../assets/manual/l-ct.png)

Select a row and expand **Histogram**. Inspect the endpoints and peaks. With the original matched grid the direct low samples stop at 20. A processed label can include values above this threshold. For mismatched grids check sampling, units and exclusions before comparing distributions.

If the intensity changes but volume agrees, inspect Source before repeating the segmentation. For the fraction use both class volumes from the same map.

[Compare results](lungcompare.md) · [Histogram](frequency.md)
