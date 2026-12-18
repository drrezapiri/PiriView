# 29.1   Prepare a matched CT and scalar pair

**3D exercise 7 · Prepare context for the next views.** Save the Shells project and start a fresh workspace. Use only Stage/Chest.nii.gz, Flow.nii.gz and Pair.nii.gz with its label companion.

1. In **File → Open** add all three. Choose **Image** for Chest and Flow. Tick **Confirm CT modality** for Chest alone because it was designed as a simulated CT. Assign Pair as **Segmentation only** against Chest.
2. Verify orientation and overlap in **Prepare and preview…** and complete the import. The two lung-like regions should occupy the dark areas in Chest. Check more than one slice.

![Figure 120. The mask association points at Chest. Flow stays an independent scalar image with arbitrary values.](../assets/manual/z-input.png)

3. In **Fusion settings → Create fused image…** choose Chest as **CT reference**, Flow as **Fused overlay**. Use **Scalar / material · sequential**, 0 to 86, then **Apply**. Review all three planes without a shift. Check **I have reviewed and accept this fused-image alignment**. Choose **Add fused series**. Use Practice flow as the description if prompted.
4. Save the project. Open **3D → Source → Pair**. In Cut plane choose Image with Chest. Clear both cut switches. In Segments clear Pair for volume-only views.

All three files have 121 × 97 × 101 samples at 1 mm spacing. Pair has 221,502 foreground voxels. A mismatch suggests the wrong input, association or transform. Revisit [Fusion](fusion.md) before continuing. [Show the CT](tissue.md) · [Derive a mask](paired.md)
