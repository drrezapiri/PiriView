# 47.2   Turn the picture without resampling

**Exercise 14 · Separate physical and screen angles.** Keep Tortuous at a physical 35° in **Stretched**. Release any drag and click the viewport for focus.

1. Shift+left-drag horizontally to rotate the displayed picture. Moving right by 66 logical pixels adds 33° at 0.5° per pixel. Press Esc during the drag to restore the starting angle.
2. Select **Fit image**. Check that the header still reads 35°. Shift+Right adds a clockwise quarter-turn. Shift+Left turns back. Shift+0 resets the displayed angle (Shift+= also resets).
3. Zoom with Ctrl+wheel and pan with the middle or right button. Check the marker against the same bend after each change.

![Figure 183. Before and after a 33° display rotation and Fit. The image, controls and section marker turn together. The labels stay readable.](../assets/manual/v-roll.png)

The 2D interaction uses gestures and shortcuts. The numeric CPR field changes physical sampling. It does not enter a screen angle. Edge letters on a planar section follow the display transform. A curved strip cannot have one patient orientation everywhere.

If a click now reaches the wrong structure, stop drawing, reset display rotation, fit and check the physical angle and active cell. A 3D camera move has no effect on these controls.

[Check a rotated ruler](sheetmetrics.md) · [All gestures](../reference/vesselkeys.md)
