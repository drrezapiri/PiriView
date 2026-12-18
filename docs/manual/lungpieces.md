# 67.4   Test connected components

**Exercise 17c.** Select the original. Apply **Remove small islands** in True 3D with **Min. island** 60 mm³. Return to the original and apply **Keep largest island** separately. Examine image 39, S = 20 mm.

![Figure 233. A size threshold on the left. The largest-component choice has no size limit field.](../assets/manual/l-piecesset.png)

![Figure 234. Original, removal below 60 mm³, largest only. Look for the isolated small low-value spot away from the central slice.](../assets/manual/l-pieces.png)

Components connect across shared faces in 3D (six neighbours) or shared edges in 2D (four). A corner touch alone does not join them. Physical size equals the count times the voxel volume or pixel area. Thick slices increase the volume attached to each centre.

Removal retains equality. At 2 mm³ per voxel, 30 voxels survive exactly. The minimum must be positive, up to 1,000,000,000. Three islands of 15 voxels each disappear. Two components remain, totalling 3,520 voxels.

Keep largest retains just one component, here 3,065 voxels. Inspect ties and verify which object survived. In 2D ranking restarts on every section. Both operations preserve or decrease defect volume. If a desired object disappears, return to the original and reduce the minimum or use targeted editing.

[Filtering](filterpieces.md) · [Numerical comparison](opcounts.md)
