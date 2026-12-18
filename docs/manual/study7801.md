# 78.1   Add an image without a mask

**Batch exercise 4 · Register an unlabelled source.** Create a separate one-channel practice project named Intake. Use Case_001_Signal.nii.gz alone. This rehearsal keeps the main study free of duplicate sources.

1. Choose **Add items… → Add files…**. Open the Signal file. In **Add Items**, check **Logical source** and **Role**. Use **Image**.

2. On the right inspect **Proposed item / source**, **Relationship**, **Geometry / review** and **Status**. Expand the item. Double-click its editable name to shorten it.

3. Choose **Preview and confirm**. Check slice content, then **Confirm proposal**. Choose **Add ready (1)**.

![Figure 269. One scalar volume can become one independent item. The mask reference control is inactive for an image.](../assets/manual/c-269.png)

**Check.** Expect one Saved case and zero imported segmentations. A project with target labels may also create a blank map. If **Choose role…** appears, resolve the ambiguity before preview. Close the practice project and reopen Signal.piribatch for the next exercise.

[Understand roles](study7802.md) · [Import a pair](study7803.md)
