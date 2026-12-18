# 28.4   Reveal several internal targets

**3D exercise 6 · See through the outer wall.** Use Stage/Gradient and Shells. For the illustrated palette, close 3D. In the [segmentation tree](tree.md) select each child and choose **Segment color**. The optional hex colours in order are #62b9ee, #ff9150, #24d8b8, #ffd669 and #e777bc. These change label styling. Save a copy if you want to retain it.

1. Reopen Shells. Clear both cut switches. Select **Heatmap → Source → Off — solid segment colors**. In **Segments** tick all five, set **All surfaces** to 100% and choose Anterior.
2. Clear Shell. Find Pearl, Oval, Branch and all three Beads. Tick Shell again. Under **Segment** select **1: Shell**, then set **Surface opacity** to 12%. Leave the others at 100%.

![Figure 118. The list controls inclusion. The lower selector targets one opacity. At right the blue wall remains visible around the contents.](../assets/manual/z-glass.png)

3. Drag to check separation. At 50% All surfaces, the shell becomes 6% and the inner surfaces 50%. Restore 100% globally. The opaque cut face has a separate switch.

Overlapping silhouettes do not establish voxel overlap. One labelmap assigns only one code per position. There is no manual stacking order. Front and back walls and several translucent layers can darken or obscure a target. Clear the outer tick or [clip](hollow.md) instead of inferring depth from brightness.

[Record this view](glassfilm.md) · [Verify the counts](unchanged.md)
