# 81.3   Correct a label without corrupting a cohort

![Figure 284. Expanded saved maps in the manager. Core changes integer between prediction maps.](../assets/manual/c-284.png)

The administrator’s **Labels…** menu acts on saved segmentation objects after review ends. Inspect checked objects first. Expand a case, then its segmentation. Check one label per case for label edits. A multi-case action may affect more than the highlighted row.

1. Use **Add blank label…** on the intended segmentation. Choose an existing destination or **Create a new segmentation**, then its reference image. Supply a unique name. This defines an empty label. A duplicate may be skipped. Read the resulting summary.

2. For a known label with a wrong name, choose **Rename label…**. Renaming changes interpretation and future matching suggestions. It cannot move pixels between classes.

3. **Set label color…** changes the visual cue. **Toggle label lock** changes its editing protection. Neither proves anatomical equivalence.

4. **Delete label…** can discard annotated positions from the current revision. Preserve a verified copy and confirm the exact targets before proceeding. Use the viewer for a selective voxel correction.

**Check the study convention.** If Core appears as value 7, inspect it visually. Where anatomy agrees, a comparison pair can explicitly map 1 to 7 without editing either source. Removing the label can turn a valid empty observation into a missing identity.

[Map equivalent labels](study9001.md) · [Empty and absent](study9301.md)
