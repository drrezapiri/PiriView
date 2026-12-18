# 78.2   Resolve a draft before adding it

![Figure 270. Unknown.nii.gz contains small integers. Check what those integers mean before choosing a role.](../assets/manual/c-270.png)

![Figure 271. Before manual correction, Signal was Ready on its own and both masks required a decision.](../assets/manual/c-271.png)

Embedded label information or an adjacent label dictionary can identify a segmentation. An eligible integer or Boolean file with at most 32 distinct values can also be a discrete image. **Choose role…** calls for a human decision. Verify the source documentation before assigning it.

| Role | Consequence |
|---|---|
| Image | Can anchor a new item. Review modality in ordinary Open if necessary. |
| Segmentation only | Enables **Primary reference**. Pick a specific image or **Standalone / native grid**. The role also applies to a mask attached to an image. |
| Ignore | Leave the source out of the proposed cases. Recheck all dependent masks. |

**Add source files…** and **Add source folder…** extend the open draft. Changes to roles, references or geometry can invalidate prior confirmations. Recheck the right side. Hover a source for details. Keep an independent map independent until you have verified its physical relationship to a source image.

[Source priority](study7702.md) · [Geometry problems](study9501.md)
