# 40.5   Trace inside a selected label

**Exercise 6 · Compare a mask route to the image route.** Open Focal.nii.gz with FocalMask.nii.gz. Select **Lumen** in the Segmentation palette. Keep it visible. Select the original Cor 65.

1. Open **Pathline Generation → Semi-Automatic → Segmentation-Guided**. This creates a new route. CT settings and extension are unavailable.
2. Use **Place Start** and **Place End** with Ctrl+click inside Lumen at Ax 25 and 185. Choose **Generate Path**. Verify that every turn remains inside the selected branch.
3. Choose **Accept** and expand **Pathlines**. Wait for the link review. Rename the result **Mask route**.

![Figure 163. The blue label constrains travel. The reviewed result reports Inside linked segmentation.](../assets/manual/v-maskroute.png)

The test used 21 controls and measured 80.23 mm. The prior CT example needed nine. The methods can agree in length while following different points. Neither automatically traces a complete vessel tree.

If the start is rejected, check the selected child label, source and physical mapping. Points are never moved inside for you. If the selection or alignment changes, recheck every retained constraint and retry.

[Why connectivity matters](gaproute.md) · [Review the linked mask](correspond.md)
