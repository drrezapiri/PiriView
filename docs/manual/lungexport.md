# 73.3   Export the numerical images

**Lung exercise 24 · Make an exchange set.** Use [exercise 8](lungmask.md) with Thoracic, Signal and both Sides labels. For this part export while the successful Mask Volume dialog is still open. Keep the same derived set for classification and processing.

1. Click **Export result…** after Create. Read which copied segmentation will be written. Select **Advanced export**, enable **Include explicit validity NIfTI maps**, choose **ZIP package** or **Unpacked folder**, then **Save** to a new location.

![Figure 257. Advanced export with explicit validity. This dialog belongs to the masked images, before the threshold result is produced.](../assets/manual/l-bundle.png)

2. Inspect the manifest and open the exported CT, Overlay and Segmentation separately. In the full matched case expect 97 × 81 × 57 and 80,072 valid positions per numerical image. The test readback matched the numerical arrays including exterior NaNs and the copied side codes.
3. The copy represents anatomy. If you expected the defect map, continue to [export the two classifications](lungwrite.md). If a crop changed dimensions, verify the transformed origin before comparing indices.

[Bundle options](bundle.md) · [Physical coverage](lungdomain.md)
