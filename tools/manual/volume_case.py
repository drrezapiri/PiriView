"""Add the Stage exercises. Run python volume_case.py in a fresh directory
with dataset.py and segmentation_case.py and their dependencies.
Use this script for the entire archive. Earlier manifests cover earlier subsets.
"""
import gzip
import hashlib
import json
from pathlib import Path
import sys
import zipfile

import nibabel as nib
import numpy as np
from segmentation_case import extended


def stage():
    shape = (121, 97, 101)
    affine = np.diag([-1., -1., 1., 1.])
    affine[:3, 3] = [60, 48, -50]
    x, y, z = np.ogrid[-60:61, -48:49, -50:51]
    gradient = np.broadcast_to(x + 60, shape).astype(np.int16)
    labels = np.zeros(shape, np.uint8)
    d = (x/53)**2 + (y/39)**2 + (z/46)**2
    labels[(d <= 1) & (d > .88)] = 1
    labels[(x+25)**2 + (y+5)**2 + (z-11)**2 <= 13**2] = 2
    labels[((x-24)/15)**2 + ((y-4)/12)**2 + ((z+9)/18)**2 <= 1] = 3
    for a, b, r in [((0, 3, -36), (0, 0, 4), 6),
                    ((0, 0, 4), (24, 0, 26), 4),
                    ((0, 0, 4), (-11, 12, 31), 4),
                    ((0, 0, -6), (-23, 8, -23), 4),
                    ((0, 0, 4), (7, -23, 17), 3)]:
        u = np.subtract(b, a)
        offsets = [i-j for i, j in zip((x, y, z), a)]
        t = np.clip(sum(i*j for i, j in zip(offsets, u))/u.dot(u), 0, 1)
        tube = sum((i-t*j)**2 for i, j in zip(offsets, u)) <= r*r
        assert not (labels[tube] == 1).any()
        labels[tube] = 4
    for a, b, c in [(-27, -6, -12), (25, 16, 16), (12, -16, -24)]:
        labels[(x-a)**2 + (y-b)**2 + (z-c)**2 <= 4**2] = 5
    lungs = ((abs(x)-26)/21)**2 + (y/30)**2 + ((z-x*.15)/42)**2 <= 1
    chest = np.where(d < 1, 45, -1000)
    chest[lungs] = -740
    chest[(x*x+(y-28)**2 < 7**2) & (abs(z) < 38)] = 610
    chest += ((x*37 + y*29 + z*41 + x*y*z) % 39 - 19)
    signal = np.where(lungs, 70 + (z+50)//5, 0)
    for a, b, c, r in [(-24, 4, 17, 15), (30, -4, -15, 11),
                       (-25, -5, -12, 2), (25, 10, 22, 1)]:
        signal[(x-a)**2 + (y-b)**2 + (z-c)**2 <= r*r] = 10
    files = {}
    report = dict(shape_xyz=shape, spacing_mm=[1, 1, 1], nifti_ras_mm=affine.tolist(),
                  gradient='Zero-based file column x. Value x at every y,z.', labels={},
                  lungs=int(lungs.sum()), cutoff=20, low=int((lungs & (signal <= 20)).sum()),
                  low_after_removing_under_60_mm3=int((signal == 10).sum()) - 33 - 7)
    for stem, data, names in [
            ('Gradient', gradient, []),
            ('Shells', labels, ['Shell', 'Pearl', 'Oval', 'Branch', 'Beads']),
            ('Chest', chest.astype(np.int16), []), ('Flow', signal.astype(np.int16), []),
            ('Pair', lungs.astype(np.uint8), ['Pair'])]:
        img = nib.Nifti1Image(data, affine)
        img.header.set_xyzt_units('mm')
        img.set_qform(affine, 1)
        img.set_sform(affine, 1)
        files['Stage/'+stem+'.nii.gz'] = gzip.compress(img.to_bytes(), compresslevel=9, mtime=0)
        if names:
            files['Stage/'+stem+'_labels.json'] = json.dumps(
                {'labels': dict(enumerate(names, 1))}, indent=2).encode()
            for k, name in enumerate(names, 1):
                v = gradient[data == k]
                report['labels'][name] = dict(id=k, voxels=v.size,
                    gradient_range=[int(v.min()), int(v.max())])
    files['Stage/Checks.json'] = json.dumps(report, indent=2).encode()
    return files


def complete():
    files = extended()
    files.update(stage())
    files['volume_case.py'] = Path(__file__).read_bytes()
    files['STAGE.txt'] = __doc__.encode() + b"""
All objects are synthetic. Do not mix the two exercises despite identical grids.
Open Gradient as Image (arbitrary units) and Shells as its Segmentation.
Separately open Chest as Image (confirm CT for this simulated CT only),
Flow as Image (arbitrary units) and Pair as Segmentation against Chest.
Keep label JSON files alongside the masks. See Stage/Checks.json and chapters
26 onwards. SHA256SUMS_3D covers all members except itself.
"""
    files['SHA256SUMS_3D'] = ''.join(
        f'{hashlib.sha256(data).hexdigest()}  {name}\n' for name, data in sorted(files.items())
    ).encode()
    return files


if __name__ == '__main__':
    dest = Path(sys.argv[1] if len(sys.argv) > 1 else 'PiriView_Tutorial_Dataset.zip')
    with zipfile.ZipFile(dest, 'x') as archive:
        for name, data in sorted(complete().items()):
            archive.writestr(zipfile.ZipInfo(name), data, compress_type=zipfile.ZIP_DEFLATED)
