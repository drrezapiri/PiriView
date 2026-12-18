# 73.4   Save labels, metrics and a check value

**Finish exercise 24.** Generate at 20 on the exported Study Signal and apply Study clean. Preserve the editable project first.

1. Choose the original in **Segmentation Results → Edit…**. Select its defect child. Open the arrow beside **Export segmentation…** and choose **Complete multiclass labelmap…**. Choose **NIfTI labelmap** and a new filename. Keep its JSON. Repeat for POST PROCESS 1 in a different file.
2. Use **NRRD labelmap** when required. For one class only use **Selected segment as binary mask…**. That export collapses the other class and exclusions to zero. A binary defect mask cannot recover the denominator on its own.
3. Repeat [Statistics](lungcompare.md) on both results. Use **Open results → Export all…** and a fresh workbook or CSV package. Save the source, result IDs, units, labels and analysis dates with the exported numbers.

| Full-grid label | Original n | Processed n |
|---|---|---|
| 0 excluded | 367,777 | 367,777 |
| 1 defect | 3,565 | 3,924 |
| 2 normal | 76,507 | 76,148 |

4. Reopen each label map against its matching geometry in a separate case. Confirm orientation, counts and corresponding positions. A wrong code table can yield a plausible image. If the grids differ check which crop and reference were exported.

The NIfTI readback verified all codes and affine positions. A standalone reimport does not recreate the original Quick result identity.

[Export formats](writeout.md) · [Round trip](roundmask.md) · [Result tables](resultswindow.md)
