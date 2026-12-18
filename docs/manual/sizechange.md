# 21.2   Shrink or expand a boundary

Start from the [clean Repair map](processing.md). For each row choose the indicated **Tool**, **True 3D**, **Radius** 2 mm and **Apply**. Inspect axial 17, record the total and undo. The control starts at 1.00 mm and accepts 0.01–100 mm.

## Erode

Keep a foreground centre only when its nearest background centre is farther than the radius. Exterior space is background. Erosion shrinks outer boundaries and enlarges cavities. A larger radius can sever a neck, remove thin structures or empty the label.

![Figure 84. Original at left. Erode at right removes the satellites and narrows the main body to 4,035 voxels or 8.070 mL.](../assets/manual/erosion.png)

## Dilate

Add eligible background centres within the radius of a foreground centre. More radius can bridge gaps, merge components or close holes. Growth stops at image limits and cannot take over another label in this panel.

![Figure 85. Original at left. Dilate at right expands Repair to 12,043 voxels or 24.086 mL. Inspect the shrinking cavity.](../assets/manual/dilation.png)

The distances use physical spacing along participating axes. A radius smaller than the nearest step can leave the grid unchanged. Reducing the radius after a destructive edit cannot restore removed detail. Undo first.

[Apply the two operations in order](order.md) · [Count the result](runstats.md)
