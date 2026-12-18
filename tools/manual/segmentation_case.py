"""Extend the original practice ZIP without changing any of its members.

Run python segmentation_case.py in a new folder containing dataset.py.
Requires Python 3.11 or 3.12, numpy, nibabel and pydicom 3.
"""
import gzip
import hashlib
import json
from pathlib import Path
import sys
import zipfile

import nibabel as nib
import numpy as np
from dataset import tutorial


def laboratory():
    shape = (128, 96, 33)
    affine = np.diag([-1., -1., 2., 1.])
    affine[:3, 3] = [64, 48, -32]
    x, y, z = np.ogrid[:128, :96, :33]
    grid = np.zeros(shape, np.uint8)
    image = np.full(shape, -500, np.int16)

    # Box with ten equally frequent levels and two isolated equal-intensity targets.
    grid[8:18, 10:18, 14:19] = 1
    image[8:18, 10:18, 14:19] = np.arange(10)[:, None, None] * 10

    def ball(col, row, radius):
        return (x-col)**2 + (y-row)**2 + (2*(z-16))**2 <= radius**2

    grid[ball(42, 22, 10)] = 2
    grid[ball(76, 22, 6)] = 5
    image[(grid == 2) | (grid == 5)] = 100

    # A cavity, three islands, an indentation, a thin spur and a step.
    grid[8:38, 56:80, 11:22] = 3
    grid[20:26, 65:71, 15:18] = 0
    grid[8:14, 64:68, 11:22] = 0
    grid[38:45, 70:72, 16] = 3
    grid[30:38, 53:56, 14:19] = 3
    grid[44:47, 58:61, 15:18] = 3
    grid[52, 70, 16] = 3
    image[grid == 3] = 150

    # The narrow bridge belongs to the second lobe. Intensities overlap.
    grid[77:101, 67:70, 16] = 6
    grid[ball(100, 68, 8)] = 6
    grid[ball(77, 68, 10)] = 4
    image[grid == 6] = 204
    texture = 196 + (x*7 + y*3 + z*5) % 9
    image[grid == 4] = texture[grid == 4]
    image[(grid == 4) & (x <= 72)] += 8
    shifted = np.where(np.roll(grid == 1, 2, axis=0), 1, 0).astype(np.uint8)
    labels = ['Ramp', 'Sphere', 'Repair', 'Target', 'Satellite', 'Neighbour']
    files = {}
    for stem, data in [('Field', image), ('Truth', grid), ('Shift', shifted)]:
        obj = nib.Nifti1Image(data, affine)
        obj.header.set_xyzt_units('mm')
        obj.set_qform(affine, 1)
        obj.set_sform(affine, 1)
        files['Lab/'+stem+'.nii.gz'] = gzip.compress(obj.to_bytes(), compresslevel=9, mtime=0)
        if stem != 'Field':
            names = labels if stem == 'Truth' else ['Shifted ramp']
            files['Lab/'+stem+'_labels.json'] = json.dumps(
                {'labels': dict(enumerate(names, 1))}, indent=2).encode()
    report = dict(shape_xyz=shape, spacing_mm=[1, 1, 2], nifti_ras_mm=affine.tolist(),
                  axial_display=17, labels={}, sphere_continuous_mm3=4*np.pi*1000/3)
    for i, name in enumerate(labels, 1):
        sel = grid == i
        values = image[sel].astype(float)
        report['labels'][name] = dict(id=i, count=values.size, volume_mm3=2*values.size,
            area_mm2_on_image_17=int(sel[:, :, 16].sum()), minimum=values.min(),
            maximum=values.max(), mean=values.mean(), median=np.median(values),
            population_variance=values.var(), population_sd=values.std(),
            percentiles={str(p): np.percentile(values, p) for p in (1, 5, 10, 25, 75, 90, 95, 99)})
    report['ramp_shift'] = dict(intersection=int(((grid == 1) & (shifted == 1)).sum()),
                                shift_mm=2, union=int(((grid == 1) | (shifted == 1)).sum()))
    files['Lab/Checks.json'] = json.dumps(report, indent=2).encode()
    return files


def extended():
    files = tutorial()
    files.update(laboratory())
    files['segmentation_case.py'] = Path(__file__).read_bytes()
    files['START_HERE.txt'] = __doc__.encode() + b"""
Keep the original README, Reference.json and SHA256SUMS for the first exercises.
SHA256SUMS_ALL covers the extended set except itself. No software is needed
to generate data before using these files. All objects are artificial.

In File > Open choose Lab/Field.nii.gz as Image. Keep CT confirmation off.
Select Lab/Truth.nii.gz as Segmentation only against Field. Keep the label
companions beside the masks. Shift.nii.gz is an optional SECOND segmentation
against Field. It shifts the Ramp object two columns without moving the grid.
See Lab/Checks.json for array-based reference values. All intensity units
are arbitrary. For growth exercises use a new empty segmentation and hide
the reference labels. Preserve the originals for repeat comparisons.
"""
    files['SHA256SUMS_ALL'] = ''.join(
        f'{hashlib.sha256(data).hexdigest()}  {name}\n' for name, data in sorted(files.items())
    ).encode()
    return files


if __name__ == '__main__':
    dest = Path(sys.argv[1] if len(sys.argv) > 1 else 'PiriView_Tutorial_Dataset.zip')
    with zipfile.ZipFile(dest, 'x') as archive:
        for name, data in sorted(extended().items()):
            archive.writestr(zipfile.ZipInfo(name), data, compress_type=zipfile.ZIP_DEFLATED)
