# 23.4   Verify an export before reimport

**Exercise 16 · Prove that the labels survived.** Load unedited Field and Truth. Select Ramp and choose **Export segmentation… → Complete multiclass labelmap…**. Write **Again.nii.gz** beside the originals in a disposable copy of Lab. Keep Again_labels.json beside it.

1. Before opening the output, use a Python environment with NumPy and NiBabel in that folder. Run these lines in sequence. Both assertions must pass.

```python
import nibabel as nib, numpy as np
a = nib.load("Truth.nii.gz")
b = nib.load("Again.nii.gz")
assert np.array_equal(a.get_fdata(), b.get_fdata())
A, B = a.affine, b.affine
assert np.allclose(A, B, atol=1e-5, rtol=0)
y = b.get_fdata()
print(b.shape)
print(np.unique(y, return_counts=True))
```

2. Check 128 × 96 × 33. Codes 0–6 have **391792, 400, 2047, 7710, 2047, 455, 1053** positions respectively. The RAS+ diagonal is −1, −1, 2 with translation (64, 48, −32) mm. Both arrays and affines matched exactly in the worked export.
3. In a fresh workspace add Field and Again, set Again to **Segmentation only** against Field and preview. Check all six names and the position of Repair’s cavity. Compare with [the reference](labelmaps.md).

![Figure 99. Reimported classes. Ramp remains 1 and Neighbour remains 6.](../assets/manual/again.png)

If only 0 and 1 appear, repeat the complete export. If names are missing, check the companion and names option. Reimport establishes a new file identity and reviewed associations. Save a [project](returnlab.md) for the workspace, tab history, measurements, keys and alignments.
