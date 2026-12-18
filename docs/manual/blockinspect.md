# 107.7   Trace one published annotation to its checkpoint

Open v1 and choose **Inspect version…**. Select Case A. Check that the Dataset line says **blocks · v1**, with one image and two segmentations. Match the source Batch case and checkpoint with your working record. The identifiers in your project will differ from this illustration.

![Figure 363. A published record identifies the source checkpoint and its digest, as well as the intended annotation role.](../assets/manual/b-contents.png)

Scroll through **Quantitative images** and **Separate segmentations**. Check the image role and file digest. For each mask check the native geometry digest and the label numbers. If selected content was projected into a smaller checkpoint, distinguish its digest from the original source record.

![Figure 364. The recorded Score and review note remain separate from image and segmentation identifiers.](../assets/manual/b-evidence.png)

Inspect fields, notes, limitations, comments and review history. Older records can lack these sections. **Ready** and **unspecified** completeness can coexist. One describes the review decision while the other describes the annotation extent. Verify the extent independently before reusing a target.

[Use a reference snapshot with its sources](blocksnapshot.md) · [Move a complete Batch project](blockportable.md)
