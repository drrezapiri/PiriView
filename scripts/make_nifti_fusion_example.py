"""Create an asymmetric synthetic CT and signed scalar overlay on one oblique grid."""
import argparse
from pathlib import Path

import nibabel as nib
import numpy as np


def write_example(folder):
    folder.mkdir(parents=True, exist_ok=False)
    x, y, z = np.indices((56, 48, 24))
    radius = ((x - 24) / 18) ** 2 + ((y - 22) / 14) ** 2 + ((z - 10) / 8) ** 2
    base = np.where(radius <= 1, 55, -850).astype(np.int16)
    overlay = np.zeros(base.shape, dtype=np.float32)
    first = (x-17)**2 + (y-20)**2 + (z-9)**2 <= 16
    second = (x-32)**2 + (y-24)**2 + (z-12)**2 <= 9
    base[first | second] = 160
    overlay[first], overlay[second] = -8, 12
    ras = np.array([[0,-1.1,0,20], [.8,0,0,-13], [0,0,2.5,40], [0,0,0,1.]])
    for name, values in (('ct',base), ('material',overlay)):
        image = nib.Nifti1Image(values, ras)
        image.header.set_xyzt_units('mm')
        nib.save(image, folder / f'{name}.nii.gz')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('new_folder', type=Path)
    write_example(parser.parse_args().new_folder)
