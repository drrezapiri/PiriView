# 18.2   Grow and accept a whole sphere

Continue Exercise 6 on Field with Isolate empty and axial image 17 selected.

1. Choose **Seeded grow · 3D → Whole volume**. Use **Threshold → Manual range** (Manual HU range for HU), **Growth → Free**, 98 to 102, **Add**, **6 (faces)**, one contact and **Max. volume** 100 mL. Check **Preview before Apply**.
2. Choose **Pick seed** and click Row 23, Col 43. Inspect the preview and number of proposed changes. Expect **2,047 voxels / 4.094 mL**. Choose **Cancel preview** to start over if the second circle appears.
3. Choose **Accept preview** and inspect the slices above and below. An ordinary segmentation Undo now reverses the volume edit.

![Figure 73. Pending seed and accepted label on the same section. Look at the seed mark and the summary, since both fills can use the same colour.](../assets/manual/ballpair.png)

## Set a physical limit

**6 (faces)** permits axis steps. **26 (+ edges/corners)** also permits diagonals through slices. Contacts run from one up to the neighbour count. A 3D grow uses **Whole volume** or **Slice range**. Use 2D for a single plane.

Max. area and Max. volume start at 100 and accept 0.001–100,000 in cm² and mL respectively. A cap applies to newly changed positions. Existing selected voxels do not consume the Add budget. Remove counts removed voxels. A cap below one voxel cannot accommodate a change. A reached cap means the result may be incomplete.

[Advanced controls](smartcontrols.md) · [Check sphere volume](counts.md)
