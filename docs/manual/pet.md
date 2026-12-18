# 10.6   Adjust a PET display

Use **Practice tracer** from Study. Select the right cell in **1×2** and double-click the PT thumbnail. Choose **Ax** image **7/13** and open **Display settings**. First read **Source units**.

![Figure 30. The automatic range in this example ends at 1.125 Bq/mL. Higher values can look equally bright until the range is widened.](../assets/manual/range.png)

1. Enter **Min** 0 and **Max** 8. Choose **Apply**. The two foci should now show a gradient. A narrow bright plateau can indicate saturation. Compare the same pixel in the status bar before and after the change.
2. Change **Colormap**. **Grayscale** maps increasing values towards white. **Inverse Gray** reverses the order. **Hot** and **Rainbow** use colour to distinguish parts of the range. Keep a consistent choice for comparisons.
3. Choose **Reset** to recover the automatic range for that volume. Check the colormap separately. Use the same explicit limits in another cell if you want to compare brightness reliably.

## When the result looks wrong

Enter finite numbers with Max greater than Min. Inspect the unit label and the acquisition. This example stores artificial PT values with a Bq/mL tag. Its 13 frames contain no evidence for a body-weight normalization. The selected display range cannot produce SUV.

A fused cell has a CT window and a separate overlay range. A scalar file merely named PET may appear with ordinary W/L controls. Leave unknown units as unknown.

[Compare positions](linked.md) · [Read calibration](calibration.md) · [Fusion controls](mapping.md)
