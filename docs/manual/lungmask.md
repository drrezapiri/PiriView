# 61.1   Mask both numerical layers

**Lung exercise 8 · Define the region.** Load the original Review Signal from [exercise 3](reusepair.md) with Sides attached to Thoracic. Check the anatomical outline first.

1. Expand **Masking → Mask Volumes…**. In Mask Volume confirm that the target is the fusion with two numerical layers. Choose **Sides** under **Segmentation**.
2. Use **Clear Selection** and tick Right and Left, or **Select All** for this two-label file. Display visibility does not select a mask. Enter Study Signal for **Output series name**.
3. Clear **Crop to selected region**. Click **Create** once. Wait for the confirmation. Use **Export result…** now if you need the [numerical package](lungexport.md). Choose **Cancel / Close** when finished.

![Figure 215. Before and after Create. The confirmation identifies an independent label copy. Export becomes available.](../assets/manual/l-mask.png)

4. Verify the masked pair replaces the three displayed inputs. Expect 57 axial slices and both sides inside a black exterior. The original source series remain available.

If Mask Volumes is unavailable, restore the loaded triplet. If the list is empty, check the reference association and import role. Return to the original pair before trying another mask.

[Crop comparison](extentlung.md) · [Threshold](lungcut.md) · [Mask principles](masklab.md)
