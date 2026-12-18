# 20.2   Move pieces between labels

**Exercise 10 · Preserve both pieces under another name.** Start each trial on unchanged Truth, label Repair, in [Field](lab.md). Save first. A move changes the codes in place, so those positions leave Repair.

1. Open **Elements…**, select rows 2 and 3. Choose **Move selected to new segment…**, enter Noise and confirm. Inspect Noise. Its two components together contain 28 voxels. Repair retains 7,682. Close, undo and reselect Repair.
2. Reopen, select the same rows and set **Destination segment** to Ramp (1). Choose **Move selected to existing segment**. This deliberately mixes intensities to demonstrate reassignment. The existing 400 Ramp voxels survive. Expect 428 after transfer.
3. Close and Undo. Redo to check the destination, then undo once more to recover the reference. If selection has changed, return to Repair and refresh the list.

![Figure 82. The new Noise label after the first trial and the original label set after moving to an existing destination.](../assets/manual/moves.png)

## Which destinations qualify?

Choose a different unlocked label in the same writable segmentation, associated with the active series. Check locks, references and image subsets if the list is empty. A component touching the destination may join it. To keep a chosen subset, select the unwanted rows and move them away. There is no copy command here.

The shared Segmentation palette follows the active series and case permissions. Workspace result lists may show only their own inputs and outputs. A restricted reference stays protected. Return to the ordinary image for inspection when a specialized plane cannot locate a piece.

[Review the source](islands.md) · [Save a separate version](save.md)
