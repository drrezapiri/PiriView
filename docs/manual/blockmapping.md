# 114.2   Confirm the proposed label matches

Open **Map labels…** for A. Check both name and stored integer. Match Block 1 to Block 7, and Marker 2 to Marker 8. Enter **Block** and **Marker** in Cohort group. Leave both tolerances inherited and choose **OK**. Repeat for B.

![Figure 381. A’s matching rows. Read the label columns above and their tolerance and group settings below.](../assets/manual/b-map0.png)

![Figure 382. On plane 6 of B, the two Block outlines coincide. Marker is the smaller separate region.](../assets/manual/b-sliceb.png)

## Why names can match

The suggestion step normalizes Unicode and case, keeps ASCII letters and digits as tokens and removes qualifying end words such as AI, pred, prediction, manual and reference. It joins the remaining tokens. A unique match on each side can be proposed.

“Left Block manual” may match “AI left block”. Left and right remain distinct. Ambiguous names, lost characters or abbreviations can defeat this test. Validate the target in the images even when the proposed pair looks plausible.

**Cancel** abandons the current edits. **Remove** drops one row. Reopen the mapping after changing a selector and inspect the resulting pair count before running.

[Choose a reference and a comparison](blockpair.md) · [Handle the renamed target in C](blockfocus.md)
