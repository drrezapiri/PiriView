# 67.7   Reverse two operations

**Lung exercise 18 · Isolate the effect of order.** Use original Study Signal at 20, both labels, full extent and True 3D. Set every radius to 2 mm.

1. Create Study oc. Add **Opening**, then **Closing**. Select the second row to verify the radius. Save, apply to Lung perfusion and record the result identity.
2. Start a **New package** called Study co. Enter the same rows, select Closing and click **Up**. Verify that Closing is now first. Save. Reselect the original and apply.

![Figure 237. The two saved orders as prepared in the editor. The first row executes first.](../assets/manual/l-steps.png)

![Figure 238. Selected final steps with identical 2 mm radii.](../assets/manual/l-orderset.png)

![Figure 239. Original, Opening then Closing and the reverse. Inspect the remaining projections on the large focus.](../assets/manual/l-order.png)

3. Compare 2,764 with 3,828 defect centres. The difference is 1,064 centres or 2.128 mL, despite identical settings apart from order. If equal, verify the saved step lists and selected results.

Early opening can remove a thin connection before closing can reinforce it. Early closing can join a structure that survives the later opening. These operations are not inverses. Compare a third sequence using [Study clean](recipe.md).

[Changes from baseline](orderdelta.md) · [Graph](orderplot.md)
