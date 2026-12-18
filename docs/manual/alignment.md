# 12.3   Test and reverse a manual shift

**Inside the Thorax and Signal preview**, note where the two peaks lie before changing anything. They are already aligned in the tutorial. The following deliberate error teaches the direction convention.

1. Check **Show manual alignment controls**. Scroll the controls if needed. Set **X · left (+), mm** to +10. Leave Y, Z and rotations at zero.
2. Inspect the larger focus in the axial preview. With L on screen right, positive X moves the overlay towards screen right. The CT stays fixed.

![Figure 41. A deliberate 10 mm shift separates the bright signal from its target. Do not save this displaced alignment.](../assets/manual/shifted.png)

3. Choose **Reset to original coordinates**. Inspect all three previews again. The peaks should return to their targets. Then review and accept only the restored alignment, as in [Create a fusion](fusion.md).

## Know which reset you need

Translations use patient axes. Positive X is left, positive Y posterior and positive Z towards the head. Fields allow ±5,000 mm. **Rotate X**, **Rotate Y** and **Rotate Z** rotate the overlay about the CT volume centre, with ±180° available. The arrow controls step by 0.5 mm or 0.5°. These rigid adjustments preserve shape. They cannot correct deformation.

Adjustments are relative to the alignment at opening. Zeroing the adjustments returns to that starting transform. **Reset to original coordinates** instead requests the original coordinates. When editing an existing reviewed transform, choose **Cancel** to leave it untouched.

> **Check**   A missing overlay can mean no overlap. Restore coordinates and verify sources and coverage before adjusting opacity. Do not confirm an uncertain relationship.

[Edit a saved pair](paircare.md) · [Inspect with a curtain](curtain.md)
