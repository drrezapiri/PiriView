# 148.3   Correct a copy and retain the original

**Tutorial 21 · Make a traceable correction.** Continue with Case_001. Keep the supplied Prediction and Reference files unchanged. Save the original project, then choose **File → Save Project As…** with a distinct reviewed filename.

1. Hide Reference. Select Core under the prediction in the working copy. Record the original name and the new reviewed identity. Check locks and **Elements…**. Double-click an element to locate it before considering removal.
2. Use **Brush** with a small **Diameter** on the native section to add missed foreground. Use **Eraser** for excess. Release to commit. Use **Undo segmentation action** after any unintended overwrite. Repeat the review on adjacent sections.

![Figure 472. Enlarged detail from the manual brush exercise. The small eraser trims one edge of a practice label. This image uses Field, not an AI run.](../assets/manual/a-erase.png)

3. If cleanup is justified, use [Post-processing](processing.md), check extent and **Apply** on the copy. Recheck all planes. Save the edited project. From **Export segmentation…** choose **Complete multiclass labelmap…** with a fresh name and retain the sidecar.

Reopen both maps on the source to compare before and after. Keep the correction log. A reviewer who has seen the prediction is not an independent blinded annotator. Report assisted correction separately from raw performance.

[Rehearse review on a known discrepancy](aireview.md) · [Set up a saved collection](aibatch.md)
