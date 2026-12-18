# 15.1   Read the image and its masks

An image series supplies values and a grid in space. A segmentation is another grid containing integer codes. Zero means background. A label gives a positive code a name and colour. PiriView also calls it a **segment**. An **element** is one connected piece of that label. Several pieces may have the same code.

![Figure 59. Field with two segmentations. Shift has one label. Truth has six. All three pink pieces at lower left belong to Repair.](../assets/manual/family.png)

## Follow one voxel

Within Truth a voxel can be Ramp or background, never both. Shift has its own grid of codes and can also mark that location. Hide Shifted ramp to reveal the edge of Ramp underneath. Two overlays may look like one structure.

A **binary** file answers one question at each position, typically with 0 or 1. A **multiclass** file distinguishes several labels. A drawn ROI measures a region on its defining plane. A segmentation supports editing across slices, volume measurement and mask export.

[Open Field](lab.md) · [ROI tools](appearance.md) · [Explore elements](islands.md)
