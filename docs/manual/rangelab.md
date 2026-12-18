# 17.3   Apply a range through the volume

**Exercise 5 · Predict a global result.** Return to empty Isolate on Field. Use the same threshold tool and 98 to 102. Keep a clean copy. **Add** can replace other unlocked codes and **Remove** can erase the active code throughout the requested extent.

1. Choose **Slice range**. Set first and last to 17 in Axial. Check the source plane and **Apply range**. Expect 430 additions. Undo once.
2. Change to **Whole volume → Add → Apply 3D**. Expect 2,502 additions. Scroll through the result. The large sphere spans more slices than the small one.
3. Open **Elements…** to check two pieces. Close it and undo the volume edit before [growing a single piece](seedvolume.md).

![Figure 71. The whole-volume summary counts both objects. One displayed section cannot show the full volume.](../assets/manual/alllevels.png)

2,047 + 455 = 2,502 voxels. Each occupies 2 mm³, so the total is **5.004 mL**. The report counts changes. Repeating Add over a completed result may give zero.

## Restrict the operation

Slice numbers are one-based and inclusive along the displayed native orientation. Recheck both endpoints after switching axes or series. Where a specialized view offers **Current plane** or **Native axial range**, the latter uses source axial numbering. A hidden overlay, zoom rectangle or drawn ROI does not limit this global test. Use brush strokes, locks or a separately [masked source](masklab.md) when appropriate.

If a circle is incomplete, check finite coverage, source values and locks before widening the interval. Use **Remove** with care. It affects all matching parts of the target inside the scope.
