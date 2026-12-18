# 55.2   Assemble a reproducible case

Extract the complete tutorial ZIP. Work only in **Pulmonary** unless a section specifies Stage. An older exercise uses a different Signal at the ZIP root. Keep each label JSON alongside its .nii.gz file.

| File stem | Role and reason to load it |
|---|---|
| Thoracic | Synthetic CT background with unequal air spaces and a dense posterior landmark. |
| Signal | Heterogeneous overlay with a peripheral low region, a high centre, small islands and exact ties. |
| Sides | Anatomical reference. Right = 1, Left = 2. Together these labels define the bilateral mask. |
| Offset or Repair | Alternative masks with a misplaced origin or deliberately wrong contents. |
| Coarse, Partial, Shift | Alternative overlays for spacing, coverage and displacement tests. |
| Tenfold or Later | Alternate scale or second observation. Use one overlay per run. |
| Expected | Independent two-class answer at 20. Inspect separately as Segmentation only against Thoracic. |

**Default case for exercises 1–25.** Use Thoracic, Signal and Sides in a fresh editable local workspace. Start each variation from these originals with just the indicated substitution. Save before replacing a case. Use no manual shift, both sides, cropping off and Cutoff 20 unless specified.

Thoracic has 97 × 81 × 57 centres at 1 × 1 × 2 mm. In left, posterior, superior (LPS) millimetres, centre (i, j, k) is (i − 48, j − 40, 2k − 56) for file indices starting at zero. Image 29 is at zero. Checks.json records the file affine in RAS, with the first two physical signs reversed.

[Open the case](lungstart.md) · [Check reference arrays](lungverify.md)
