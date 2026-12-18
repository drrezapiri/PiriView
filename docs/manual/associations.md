# 9.5   Associate a mask with several images

**Reference** means the image used to check the mask's spatial position. **Membership** controls where its labels appear. One mask can have several memberships while keeping a single original grid.

## Set the reference first

1. Start with Thorax, Regions and Signal. Choose **Segmentation only** for Regions. Select Thorax as the reference. For a mask with its own usable geometry you can instead select **Independent segmentation view** to inspect the mask alone.
2. Choose **Associate with images…**. Check each intended image. Use **Labels…** to select a subset per image. Initially all labels on a checked image are included. In Add mode use **Use an already-open image…** for an existing reference or **Add already-open images…** for more members.
3. Review each preview. Regions should match Thorax. Expect an unlinked file such as Signal to remain pending as an additional target unless a supported relationship is established. A pending view has no foreign overlay. Do not edit the mask to compensate.
4. After import select the mask or a label and use **Segment → Associated series…** to adjust memberships. With nothing selected, choose the mask from the list. Recheck each association after an alignment change.

## Understand what is shared

A validated shared frame or supported reviewed alignment can make another membership usable. The fused view uses the CT reference's membership. Hiding a label affects all images sharing it. Use membership subsets to limit it to particular images.

Removing display membership from the reference leaves its coordinate role intact. Reimporting the same mask in Add can merge memberships while keeping edits, visibility and existing subsets. Narrow them explicitly. Import or association changes can clear segmentation undo history. Save first.

> **Check**   **Remove selected** and **Clear list** act on pending inputs. Restore or remove a missing target from the associations before preparing again. Finish selecting references before confirming the review.

[Drawing and export](erase.md) · [Coordinate links](linking.md) · [Removal](series.md)
