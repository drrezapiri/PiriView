# 47.1   Rotate the physical sampling sheet

**Exercise 13 · Sample different anatomy.** Open Tortuous.nii.gz in the [Stretched comparison](stretchview.md). Start with an unrotated display.

1. Hover over the CPR image. Wheel one step to change the physical angle by 1°. Shift+wheel changes it by 5°. Keep Ctrl released.
2. Open **Views → CPR → Advanced rotation**. Use **CPR angle slider** for whole degrees from 0 to 359. Enter 35.00° in **Precise CPR angle** and confirm. It accepts 0.00–359.99°.
3. Watch the cell’s angle change. Its vertical scrollbar also spans 0–359.99°. Wait for the settled sheet. Use **Reset CPR rotation** for 0°.

![Figure 182. The Stretched strip changes between 0° and 35°. The same path is being resampled. The cross-section stays at its saved distance.](../assets/manual/v-angle.png)

Each CPR mode can remember its own angle in the cell. Straightened rotates each local transverse vector. Stretched changes the fixed direction and its available coverage. Projected changes the orientation of the ribbon and projection frame. The resulting values and contour context can change.

If the wheel magnifies instead, release Ctrl. If a contour or segmentation draft is active, finish or cancel it first.

[Turn the display](rollpath.md) · [Saved geometry](recallv.md)
