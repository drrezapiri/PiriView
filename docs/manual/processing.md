# 21.1   Plan a postprocessing comparison

Use Field with original Truth. Select Repair. Set **Mode → Post-processing**. Each **Apply** replaces the selected label’s voxel result inside the chosen extent. Its code, name and colour remain. Other codes and protected regions limit additions. Keys are separate from the edited voxels.

> **Stop before Apply**   Keep a clean saved project. A successful change is one segmentation Undo. Undo after every independent trial on the following pages. Verify 7,710 voxels or 15.420 mL before each one.

![Figure 83. Repair before processing and the Tool, Extent, Radius and Apply controls. Turquoise is a display colour chosen for this comparison.](../assets/manual/processpanel.png)

| Extent | Operation domain |
|---|---|
| Current slice | The active native section. A supported specialized Current plane uses the displayed plane. |
| Every slice (2D) | Each slice separately in Plane set to Axial, Coronal or Sagittal. Components may split between planes. |
| True 3D | Neighbours can cross slices. Use this for all eight comparisons here. |
| All 3 planes | Fill holes only. Axial, then coronal, then sagittal. Later passes see earlier fills. |

The initial controls show Erode and Current slice. Check the visible extent and values after switching tools. A fixed grid has discrete steps. In Field, 2 mm reaches two in-plane steps or one slice. In 2D the same pixel count has twice the physical area in a coronal section as in an axial one.

There is no general whole-map Boolean expression editor in this panel. Use [Combine](combining.md) for exclusive maps and [packages](packages.md) for eligible workspace results.
