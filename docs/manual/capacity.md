# 33.2   Work within memory limits

The main application, a temporary snapshot and the rendering process can coexist. Allow working disk space as well as RAM and graphics memory. Initial preparation can take longer than turning an already prepared scene.

**Heatmap display limit** reports the requested shape in Z,Y,X, estimated host and texture needs and allowances in MiB, and the maximum axis. Compare these with the Heatmap panel, which lists dimensions in X,Y,Z order.

| Budget | How PiriView estimates it |
|---|---|
| Host | Half the available physical memory less 32 MiB working reserve and other layer costs. Each output voxel budgets 12 host bytes. |
| Texture | 8 bytes per output voxel. It can use half the reported free NVX memory or one third of dedicated video memory for a single identifiable Windows adapter. |
| Unknown capacity | A 384 MiB graphics allowance and a fallback axis limit of 2048 before context discovery. A current context can supply its actual 3D texture limit. |

These are allocation estimates, not minimum hardware specifications. Other volumes, retained grids, driver allocations and other programs can still exhaust memory.

1. Turn off CT and fused volumes. Start with a solid surface. Then choose one segment and **Automatic** or **Low resolution** for the [heatmap](texture.md).
2. Keep the source and selection steady while varying range, map and opacity. Those adjustments can reuse the grid. A source, label or resolution change can require a replacement while the previous grid still exists.
3. If necessary use **Close 3D** in the main viewer. Reopen with fewer layers. A visual crop alone need not release texture memory. For a smaller source create a separate [masked volume](masklab.md) and verify its coverage.

[When a change fails](black3d.md) · [Inspect the hardware](graphics.md)
