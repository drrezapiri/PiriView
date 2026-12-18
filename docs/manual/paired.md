# 32.1   Create a matched masked result

**3D exercise 20 · Generate two complementary labels.** Resume the [Stage Chest, Flow and Pair fusion](chest.md). In 3D briefly show Pair at 100% over Chest at 4% in Composite with the face and clipping off. Check the two sides. Close 3D.

1. Choose **Lung Perfusion → Volume Selection → Existing Fusion series**. Select the reviewed Chest/Flow pair under **Fusion series** and click **Load Volumes**. Verify the fused view and both numerical sources.
2. In **Masking → Mask Volumes…** choose Pair as Segmentation and tick Pair. Use Paired lungs for **Output series name**. Keep **Crop to selected region** checked. Choose **Create**. Confirm that the displayed sources have changed to the masked set.
3. In **Segmentation → Threshold** wait for the range. Set **Cutoff** to 20. Check **Preview** at several depths, then click **Segmentation generation**. Inspect the resulting Lung perfusion entry.

![Figure 135. Original Pair over the faint CT, then the generated labels with the green complement at 15%. Four red objects include two small islands.](../assets/manual/z-pairbase.png)

Valid overlay samples at eligible mask centres at or below 20 supply 19,762 **Perfusion defect** voxels. Above 20 gives 201,740 **Normal perfusion** voxels. The sum is 221,502. These are synthetic categories. No clinical interpretation follows.

If the range or count differs, check that Flow supplies the overlay, the alignment is unchanged and Pair was applied to the fusion. [Open both results](postscene.md) · [Volume masking](masklab.md)
