# 21.6   Filter by size or rank

Start each trial with [original Repair](processing.md). Use **True 3D**. Each foreground component is connected through shared faces. In a 2D extent the corresponding rule uses shared edges. Neither tool shaves the rim of a retained piece.

## Remove small

Set **Min. island** to 60 mm³ and apply. The limit must be positive, up to 1,000,000,000. Enter it explicitly if the shared field is zero. Pieces strictly smaller than the limit disappear. Equality survives. At 54 mm³ the 27-voxel piece would remain. Increasing the limit risks removing real isolated structures.

![Figure 90. Original and Remove small. Losing 54 and 2 mm³ leaves 7,682 voxels or 15.364 mL.](../assets/manual/removing.png)

## Keep largest

Undo. Choose **Keep largest** and apply. Only one largest component survives. There is no size parameter. Inspect equal-size ties manually. A large unwanted component may win. A small piece attached by a single face survives with the main object.

![Figure 91. Original and Keep largest. Here the answer is again 7,682 voxels. Two sizeable objects would distinguish the rules.](../assets/manual/largest.png)

Both operations can only preserve or reduce volume. In 2D the cutoff uses mm² and rank is local to each section. With thick slices, a small spot can be part of a long structure. Undo and use [manual element selection](islands.md) if location matters more than size.

[Build a sequence](clean.md)
