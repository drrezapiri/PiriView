# 21.7   Combine steps and check the total

**Exercise 11 · Remove noise and repair a cavity.** Load Field and Truth, select Repair and save a clean project. Use **Segment color** for turquoise if desired. Set **Post-processing → True 3D** throughout.

1. Choose **Remove small**. Enter **Min. island** 60 mm³, then **Apply**. Check one piece remains with 7,682 voxels. Check the spur was preserved.
2. Choose **Fill holes**. Reset **Max. hole** to **All holes**. Apply. The cavity should close and the external notch should remain. If the cavity persists, check for a leftover positive limit or a connection to the outside.

![Figure 92. Untreated Repair and the result of two successive edits. Count the small objects and inspect the square cavity.](../assets/manual/cleanpair.png)

**Exercise 12 · Test why order matters.** Begin again from the same clean project.

1. Set **Remove small** to 15,400 mm³. The large component alone is only 15,364 mm³. Applying would remove all three pieces. Try only on the practice copy. Undo.
2. First **Fill holes** with zero limit. Now **Remove small** at 15,400 mm³. The filled main component has 15,580 mm³ and qualifies to stay. Inspect **Elements…**.
3. Use **File → Save Project As…** with another name. If the result is empty, check order, units and extent. Undo each applied change or reopen the original.

The first sequence gives 7,710 − 28 + 108 = **7,790 voxels**. Compare the [measured volumes](comparevol.md). For repeatable Lung workflows see [saved packages](packages.md).
