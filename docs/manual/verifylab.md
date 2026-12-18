# 25.11   Verify the synthetic references

Keep the extracted examples. The earlier **Reference.json** covers the original exercises. **Lab/Checks.json** records array measurements for each new label. **SHA256SUMS_ALL** covers the extended set apart from itself. The original checksums still apply to the original files.

## Repeat the checks independently

In a Python environment with NumPy and NiBabel, work from the extracted tutorial folder. These lines read the files without importing PiriView. NIfTI array order here is x, y, z. Image 17 uses zero-based index 16.

```python
import nibabel as nib, numpy as np
a = nib.load("Lab/Field.nii.gz")
b = nib.load("Lab/Truth.nii.gz")
assert np.allclose(a.affine, b.affine)
x, labels = a.get_fdata(), b.get_fdata()
dv = abs(np.linalg.det(b.affine[:3, :3]))
print(np.bincount(labels.astype(int).ravel()))
v = x[labels == 1]
print(v.size, dv*v.size, v.mean(), v.std())
print((labels[:, :, 16] == 1).sum())
```

The first count is background. The six label counts should be **400, 2,047, 7,710, 2,047, 455 and 1,053**. Multiply by 2 mm³. Ramp has 400 samples and population SD 28.7228. The final line gives 80. Check the [Ramp statistics](moments.md), [sphere](counts.md) and [round trip](roundmask.md). If an exported image gives different results check the selected code, binary mapping, affine, axis order and prior edits.

To regenerate, copy **dataset.py** and **segmentation_case.py** from the ZIP into a new directory. Use Python 3.11 or 3.12 with NumPy, NiBabel and pydicom 3. Run **python segmentation_case.py** there. It writes a new archive and refuses to replace an existing one. Floating-point text or compression can differ with library versions. Check decoded arrays and geometry.
