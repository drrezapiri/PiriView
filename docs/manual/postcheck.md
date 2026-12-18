# 32.3   Check that the right pieces disappeared

**Continue 3D exercise 21.** Compare only the red label from [each map](postscene.md), using Anterior and full opacity. The two large components remain. Look above the right object and below the left one in the original.

![Figure 137. Original and POST PROCESS 1. Both small islands disappear. Each view was fitted to visible bounds, so compare counts before drawing conclusions about size.](../assets/manual/z-defects.png)

| Label | Original voxels | After Cleanup |
|---|---|---|
| Perfusion defect | 19,762 | 19,722 |
| Normal perfusion | 201,740 | 201,780 |
| Combined | 221,502 | 221,502 |

1. In [Statistics](runstats.md) select each result in turn, use its associated masked image, whole volume and both labels. Check **Region positions** and **Volume**. Each retained voxel represents 1 mm³.
2. Check 33 + 7 = 40 voxels removed from defect. The package rebuilds the complementary class within valid coverage. These 40 join Normal perfusion. Background stays outside both classes.
3. Keep the two result names with their exports. Save and reopen the project before repeating the comparison. If a number differs, verify the package contains one step, the cutoff was 20 and the original was selected as input.

For the illustrated pair, PiriView generated and published both results, wrote and reread the temporary scenes and rendered them with the same mask arrays and spatial transforms. This verifies this synthetic path on Linux. [Coverage](missing3d.md) · [Make a movie](resultfilm.md)
