"""Generate the PiriView practice case without downloading any data."""
import gzip
import hashlib
import json
from pathlib import Path
import sys
import zipfile

import nibabel as nib
import numpy as np


def practice_series(files, thorax, signal):
    """Small synthetic reader fixtures. These are not clinical DICOM exports."""
    from io import BytesIO
    from pydicom.dataset import Dataset, FileMetaDataset
    from pydicom.uid import (ExplicitVRLittleEndian, CTImageStorage, RLELossless,
                             EnhancedPETImageStorage, generate_uid)

    def uid(key):
        return generate_uid(entropy_srcs=["PiriView practice v1", key])

    def image(series, name, number, pixels, z, pet=False):
        ds = Dataset()
        ds.file_meta = FileMetaDataset()
        ds.file_meta.TransferSyntaxUID = ExplicitVRLittleEndian
        ds.SOPClassUID = EnhancedPETImageStorage if pet else CTImageStorage
        ds.SOPInstanceUID = uid(f"{series}-{number}")
        ds.StudyInstanceUID = uid("study")
        ds.SeriesInstanceUID = uid(str(series))
        ds.FrameOfReferenceUID = uid("frame")
        ds.Modality = "PT" if pet else "CT"
        ds.SeriesNumber, ds.InstanceNumber = series, number
        ds.SeriesDescription = name
        ds.PatientName, ds.PatientID = "SYNTHETIC", "PRACTICE"
        ds.ImageOrientationPatient = [1, 0, 0, 0, 1, 0]
        ds.ImagePositionPatient = [-120, -100, z]
        ds.PixelSpacing = [2, 2] if pet else [1, 1]
        ds.SliceThickness = 4 if pet else 2
        ds.Rows, ds.Columns = pixels.shape[-2:]
        ds.SamplesPerPixel = 1
        ds.PhotometricInterpretation = "MONOCHROME2"
        ds.PixelRepresentation = 1
        ds.BitsAllocated = ds.BitsStored = 16
        ds.HighBit = 15
        ds.RescaleType = "BQML" if pet else "HU"
        ds.RescaleSlope = .125 if pet else 1
        ds.RescaleIntercept = 0 if pet else -1000
        if not pet:
            ds.WindowCenter, ds.WindowWidth = -250, 1500
        ds.PixelData = pixels.astype("<i2").tobytes()
        return ds

    def write(path, ds):
        buffer = BytesIO()
        ds.save_as(buffer, enforce_file_format=True)
        files[path] = buffer.getvalue()

    for i, index in enumerate(range(44, 19, -1), 1):
        plane = thorax[:, :, index].T + 1000
        z = 2*(index-32)
        write(f"Study/Base/{i:02}.dcm", image(1, "Practice base", i, plane, z))
        enhanced = plane + np.rint(signal[:, :, index].T*80)
        ct = image(2, "Practice second", i, enhanced, z)
        ct.compress(RLELossless, generate_instance_uid=False)
        write(f"Study/Second/{i:02}.dcm", ct)

    samples = np.rint(signal[::2, ::2, 20:45:2].T*8)
    pet = image(3, "Practice tracer", 1, samples, -24, pet=True)
    pet.Units, pet.NumberOfFrames = "BQML", len(samples)
    shared, orient, measures = Dataset(), Dataset(), Dataset()
    orient.ImageOrientationPatient = pet.ImageOrientationPatient
    measures.PixelSpacing, measures.SliceThickness = pet.PixelSpacing, 4
    shared.PlaneOrientationSequence, shared.PixelMeasuresSequence = [orient], [measures]
    pet.SharedFunctionalGroupsSequence = [shared]
    pet.PerFrameFunctionalGroupsSequence = []
    for z in range(-24, 25, 4):
        frame, position, transform = Dataset(), Dataset(), Dataset()
        position.ImagePositionPatient = [-120, -100, z]
        frame.PlanePositionSequence = [position]
        transform.RescaleSlope, transform.RescaleIntercept, transform.RescaleType = .125, 0, "BQML"
        frame.PixelValueTransformationSequence = [transform]
        pet.PerFrameFunctionalGroupsSequence.append(frame)
    write("Study/Tracer/frames.dcm", pet)


def tutorial():
    """Voxel axes increase left, posterior, superior. NIfTI stores RAS+."""
    affine = np.array([[-1., 0, 0, 120], [0, -1, 0, 100],
                       [0, 0, 2, -64], [0, 0, 0, 1]])
    x, y, z = np.ogrid[-120:121, -100:101, -64:65:2]
    shape = (241, 201, 65)
    image = np.full(shape, -1000, dtype=np.int16)
    labels = np.zeros(shape, dtype=np.uint8)
    texture = ((x * 317 + z * 127 + y * 223 + x*y*13 + z*x*y) % 25) - 12

    def oval(cx, cy, cz, a, b, c):
        return ((x-cx)/a)**2 + ((y-cy)/b)**2 + ((z-cz)/c)**2 < 1

    def fill(where, value):
        image[where] = (value + texture[where]).astype(np.int16)

    # Thorax-inspired shapes, with deliberately simplified anatomy.
    fill(oval(0, 0, 0, 112, 84, 175), -72)
    fill(oval(0, 0, 0, 105, 78, 162), 40)
    for side in (-1, 1):
        cx = side * (48 + z//17)
        lung = oval(cx, -1, 10, 40, 60, 85)
        fill(lung, -770)
        for k in range(-2, 3):
            vessel = ((x-side*(42+z//4))**2 + (y-7-k*(12+z//13))**2 < (3+k%2)**2)
            fill(vessel & lung, 115)
        for k in range(-3, 4):
            fill(oval(94*side, k*14, 0, 5, 9, 180) & (abs((z+y//3+6) % 22-11) < 4), 390)
        fill(oval(24*side, 57, 0, 16, 8, 155), 55)
    fill(oval(12, 0, -30, 36, 44, 58), 65)
    fill(oval(19, -5, -33, 22, 28, 54), 152)
    fill(oval(0, 51, 0, 17, 15, 155), 440)
    fill(oval(0, 51, 0, 13, 11, 150), 160)
    fill(oval(0, 67, 0, 4, 9, 154), 405)
    fill(oval(23, 38, 0, 9, 9, 155), 238)
    fill(oval(0, -67, 0, 11, 4, 163), 480)
    for label, region in enumerate([oval(-61, 21, 0, 11, 9, 13),
                                    oval(67, -10, 4, 7, 7, 10)], 1):
        labels[region] = label
        fill(region, 94)
    # A and B have dark collars and a single bright centre on the middle slice.
    for cx in (-30, 30):
        image[oval(cx, -37, 0, 6, 6, 2)] = 500
        image[oval(cx, -37, 0, 4, 4, 2)] = -900
        image[oval(cx, -37, 0, 1, 1, 2)] = 1200
    signal = np.zeros(shape, dtype=np.float32)
    for cx, cy, cz, height in [(-61, 21, 0, 8), (67, -10, 4, 5)]:
        radius = (x-cx)**2+(y-cy)**2+(z-cz)**2
        signal += height * np.maximum(0, 256-radius) / 256

    files = {}
    for stem, data in [('Thorax', image), ('Regions', labels),
                       ('Offset', labels), ('Signal', signal)]:
        matrix = affine.copy()
        if stem == 'Offset':
            matrix[0, 3] += 400
        obj = nib.Nifti1Image(data, matrix)
        obj.header.set_xyzt_units('mm')
        obj.set_qform(matrix, 1)
        obj.set_sform(matrix, 1)
        files[stem+'.nii.gz'] = gzip.compress(obj.to_bytes(), compresslevel=9, mtime=0)
        if data is labels:
            files[stem+'_labels.json'] = b'{"labels":{"1":"Large focus","2":"Small focus"}}\n'
    info = dict(case="Synthetic thorax 1", dimensions=shape, spacing_mm=[1, 1, 2],
                directions=nib.aff2axcodes(affine), nifti_ras_mm=affine.tolist(),
                offset_translation_ras_mm=[400, 0, 0], indexing="zero based i,j,k",
                landmarks=[dict(name=name, index=[i, 63, 32], ras_mm=[120-i, 37, 0],
                                lps_mm=[i-120, -37, 0], value=1200)
                           for i, name in [(90, 'A'), (150, 'B')]],
                distance_mm=60, units="Synthetic values, no clinical calibration",
                labels={"0": "background", "1": "Large focus", "2": "Small focus"},
                counts=np.bincount(labels.ravel()).tolist(), voxel_volume_mm3=2,
                signal_peaks=[dict(index=[59, 121, 32], value=8),
                              dict(index=[187, 90, 34], value=5)])
    practice_series(files, image, signal)
    info["dicom_examples"] = {
        "Study/Base": "25 CT files, 241 x 201, 1 x 1 x 2 mm. Stored value minus 1000.",
        "Study/Second": "25 RLE CT files, same grid. Base plus rounded 80 times Signal.",
        "Study/Tracer": "13 enhanced PET frames, 121 x 101, 2 x 2 x 4 mm. Stored times 0.125. No SUV.",
        "study_z_mm": [-24, 24]}
    info["signal_square"] = dict(columns=[57, 61], rows=[119, 123], slice=32,
        inclusive=True, count=25, area_mm2=25, mean=7.875, population_sd=(5.6**.5)/32,
        minimum=7.75, maximum=8)
    files['Reference.json'] = json.dumps(info, indent=2).encode()
    files['dataset.py'] = Path(__file__).read_bytes()
    files['README.txt'] = __doc__.encode() + b"""

Extract all files into a writable practice folder. Keep the two JSON label
companions beside their images. Use only copies for recovery practice.

Open Thorax.nii.gz as Image. Use Regions.nii.gz as Segmentation only against
Thorax. Axial slice 33/65 has two dark-ringed bright centres 60 mm apart.
Offset.nii.gz is intentionally disjoint. Never apply it to Thorax.
Signal.nii.gz is an optional scalar image on the Thorax grid. Shared grid
does not establish an application link. No physiology or measured units.

Reference.json gives index and world coordinates, counts and signal peaks.
SHA256SUMS covers the extracted files except the checksum list itself.
The Study folder adds a synthetic CT pair and a multiframe PET example.
The DICOM objects are artificial reader fixtures, not scanner output.
All quantitative targets are illustrative. No human data or calibrated
radiotracer information are present. Leave the original image and mask
files in place when opening earlier projects.

Regeneration uses Python 3.11 or 3.12 with numpy, nibabel and pydicom 3.0.2.
Run python dataset.py in a new directory. No download is performed.
Compression and header serialization can vary by library version. Compare
the decoded arrays, units and transforms when changing environments.
"""
    files['SHA256SUMS'] = ''.join(
        f'{hashlib.sha256(data).hexdigest()}  {name}\n' for name, data in sorted(files.items())
    ).encode()
    return files


if __name__ == '__main__':
    dest = Path(sys.argv[1] if len(sys.argv) > 1 else 'PiriView_Tutorial_Dataset.zip')
    with zipfile.ZipFile(dest, 'x') as archive:
        for name, data in sorted(tutorial().items()):
            archive.writestr(zipfile.ZipInfo(name), data, compress_type=zipfile.ZIP_DEFLATED)
