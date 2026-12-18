# 15.5   Combine two labelmaps safely

Use the [reference setup with Shift](lab.md). The two Ramp masks share 320 voxels. Combining creates a new multiclass segmentation. Keep both inputs because one output voxel can hold only one code.

1. Select a label and choose **Combine…**. Check both masks, enter a distinct **Name** and inspect the order shown. Use matching native grids with a reviewed coordinate anchor. Matching dimensions alone are insufficient.
2. Leave **If masks overlap** at **Stop and report overlaps** for the first check. If overlaps stop the operation, review the competing labels. Cancel when both must survive unchanged.
3. To make an exclusive result choose **Earlier listed segmentation wins** or **Later listed segmentation wins**, then **OK**. In this example the winning Ramp can occupy all 400 positions. The losing one retains only the 80 outside their intersection.

![Figure 62. The list order sets priority. Review it before resolving a collision.](../assets/manual/combining.png)

Inspect output codes and names afresh. Inputs need labels and the total cannot exceed 4,096. Duplicate codes receive an unused positive value. To split disconnected pieces or move a subset into an existing class within a map, use [Elements](transfer.md).
