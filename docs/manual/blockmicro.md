# 117.2   Pool voxel counts before dividing

Find **Pooled / micro** under Block. Read **Pooled value** near the right. The mean and SD columns have no role in this row.

![Figure 393. The first four pooled rows are ratios. The next three contain their supporting counts.](../assets/manual/b-micro.png)

Sum the three valid count triples. TP = 256 + 40 + 16 = 312. FP = 64. FN = 64 + 0 + 16 = 80.

| Pooled calculation | Result |
|---|---|
| Dice = 624 / (624 + 64 + 80) | 0.812500 |
| IoU = 312 / (312 + 64 + 80) | 0.684211 |
| Precision = 312 / (312 + 64) | 0.829787 |
| Recall = 312 / (312 + 80) | 0.795918 |

Compare pooled Dice with macro 0.822222. Larger masks now supply more voxels. Different voxel sizes can also change the weighting. The pool uses voxel counts without physical volume correction. No pooled HD or Surface Dice follows from these counts.

[Give each eligible case equal weight](blockmacro.md) · [Account for every case behind a summary](blockexclusions.md)
