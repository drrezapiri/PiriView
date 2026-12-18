# 19.6   Repair leakage without losing the rim

**Exercise 8 · Break the connection.** Repeat Manual + Free on Field from [Exercise 7](fourways.md). Start empty. Both lobes pass 195–214. A narrower interval that still admits 204 may keep the bridge.

1. With 6 faces, increase **Min. contacts** from 1 to 5. Keep the same seed. Inspect a fresh preview and the volume. The result falls from 3,100 to **1,709 voxels**. The second lobe disappears, but parts of the first surface also disappear.
2. Cancel. Restore one contact. Try Manual + Compact at strength 1. Inspect at least the central section and one near each end. If the boundary retreats too far, reduce strength or add an interior seed near the missed edge.
3. Accept the most defensible result. Use Manual with a small **Brush** to restore missed portions and **Eraser** for leakage. Verify all planes. Undo or reopen the clean project if an adjacent class has been overwritten.

![Figure 80. Five contacts interrupt the narrow route but also reject weakly supported boundary voxels.](../assets/manual/contactcheck.png)

## Choose a method by structure

For the isolated upper sphere Free at 98–102 already gives the reference count. On the irregular Repair block, a compact model may discard the spur. If a leak is disconnected use [Elements](islands.md). A connected bridge must first be broken in every relevant plane. Use [Statistics](runstats.md) to record the result and retain the original mask for comparison.
