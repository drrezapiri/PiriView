"""Deterministic geometry, generated in a new test directory only."""
from pathlib import Path
import hashlib
import json


def sha(b):
    return hashlib.sha256(b).hexdigest()


def write(path, obj):
    path.write_text(json.dumps(obj, indent=2) + "\n", "utf-8")


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def data(STATE):
    import numpy as np
    import nibabel as nib
    out = STATE / 'Synthetic'
    out.mkdir(exist_ok=True)
    x,y,z = np.ogrid[-80:80, -64:64, -48:48]
    body = (x/74)**2 + (y/58)**2 + (z/52)**2 < 1
    lungs = ((abs(x)-32)/23)**2 + (y/39)**2 + (z/39)**2 < 1
    defect = lungs & (((x-38)/17)**2 + ((y-4)/21)**2 + (z/23)**2 < 1)
    rod = ((x+1)**2 + (y+10)**2 < 7**2) & (abs(z)<38)
    ct = np.where(rod,410,np.where(lungs,-760+(y//3),np.where(body,48,-1000))).astype('int16')
    scalar = np.where(defect, 8 + z//6, np.where(lungs, 75 + x//4 + y//5, -12)).astype('int16')
    affine = np.diag([1.5,1.5,2.,1.])
    affine[:3,3] = [-120,-96,-96]
    inventory = {}
    for name, grid in [('01_CT', ct),('02_signal',scalar),('03_lungs', lungs.astype('uint8')),
                       ('04_classes', (2*lungs-defect).astype('uint8'))]:
        image = nib.Nifti1Image(grid, affine)
        image.header.set_xyzt_units('mm')
        path = out / (name + '.nii.gz')
        nib.save(image, path)
        saved = nib.load(path)
        require(np.array_equal(saved.dataobj,grid) and np.allclose(saved.affine,affine), 'Failed NIfTI round trip')
        inventory[path.name] = sha(path.read_bytes())
    require(np.array_equal(lungs & (scalar < 30), defect), 'Bad phantom threshold')
    write(STATE/'synthetic.json', dict(files=inventory, lung_voxels=int(lungs.sum()),
        low_signal_voxels=int(defect.sum()), low_signal_percent=100*defect.sum()/lungs.sum()))
    print('Synthetic data:',out)



def dicom(folder):
    import numpy as np
    import pydicom
    from pydicom.dataset import FileDataset, FileMetaDataset
    from pydicom.uid import CTImageStorage, ExplicitVRLittleEndian, RLELossless, generate_uid
    pixels = np.arange(4096, dtype="<i2").reshape(64, 64)
    study = generate_uid()
    for compressed in (False, True):
        uid = generate_uid()
        meta = FileMetaDataset()
        meta.MediaStorageSOPClassUID = CTImageStorage
        meta.MediaStorageSOPInstanceUID = uid
        meta.TransferSyntaxUID = ExplicitVRLittleEndian
        path = folder / ("rle.dcm" if compressed else "plain.dcm")
        ds = FileDataset(str(path), {}, file_meta=meta, preamble=b"\0" * 128)
        ds.SOPClassUID, ds.SOPInstanceUID = CTImageStorage, uid
        ds.SeriesInstanceUID, ds.StudyInstanceUID = generate_uid(), study
        ds.Modality, ds.InstanceNumber = "CT", 1
        ds.Rows = ds.Columns = 64
        ds.PixelSpacing, ds.SliceThickness = [1., 1.], 1.
        ds.ImagePositionPatient = [0., 0., 0.]
        ds.ImageOrientationPatient = [1., 0., 0., 0., 1., 0.]
        ds.SamplesPerPixel, ds.PhotometricInterpretation = 1, "MONOCHROME2"
        ds.BitsStored = ds.BitsAllocated = 16
        ds.HighBit, ds.PixelRepresentation = 15, 1
        ds.PixelData = pixels.tobytes()
        if compressed:
            ds.compress(RLELossless)
        ds.save_as(path, enforce_file_format=True)
        require(np.array_equal(pydicom.dcmread(path).pixel_array, pixels), "DICOM decode mismatch")


def viewer(folder):
    import socket
    import numpy as np
    import nibabel as nib
    from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
    from piriview.main import ApplicationCoordinator
    from piriview.app.importing import ImportChoice, ImportRole
    from piriview.fusion.workspace import FusionWorkspace
    from piriview.quantification import calculate, VolumeInputs, Grid, VolumeSpec
    from piriview.ui.help import HelpDialog, PAGES, ABOUT, application_version, read_page

    def offline(*args, **kwargs):
        raise RuntimeError("Unexpected network attempt in offline check")
    socket.getaddrinfo = socket.socket.connect = offline
    app = QApplication([])
    app.setOrganizationName("PiriView Diagnostics")
    app.setApplicationName("Synthetic viewer")
    co = ApplicationCoordinator(app, folder / "test-profile")
    co._open_local()
    app.processEvents()
    w = co.window
    c = w.controller
    require(w.isVisible() and c.current_user.device_local and co.authentication is None, "Local startup")
    require(all(read_page(p).strip() for p in PAGES if p != ABOUT), "Help missing")
    dlg = HelpDialog(w, ABOUT)
    require(application_version() in dlg.reader.toPlainText(), "Wrong About version")
    dlg.close()
    paths = sorted((folder / "Synthetic").glob("*.nii.gz"))
    scan = c.scan_import(paths)
    keys = [next(v.key for v in scan.candidates if v.descriptor.source_path == str(p)) for p in paths]
    choices = [ImportChoice(keys[i], ImportRole.IMAGE, reviewed=True, confirm_ct=i == 0) for i in range(2)]
    choices += [ImportChoice(k, ImportRole.SEGMENTATION, target_id=keys[0], reviewed=True) for k in keys[2:]]
    c.commit_import(c.prepare_import(scan, choices, replace_workspace=False))
    fuse = FusionWorkspace(c.imaging)
    fuse.select_sources(*keys[:2])
    for axis in range(3):
        fuse.preview(axis)
    result = fuse.commit(description="Synthetic alignment", confirmed=True)
    c.assign_series_to_cell(result.dataset_id, cell_id=0)
    im = nib.load(paths[3])
    grid = np.ascontiguousarray(np.asarray(im.dataobj).transpose(2, 1, 0))
    stats = calculate(VolumeSpec("phantom", 1), VolumeInputs(
        grid, Grid(grid.shape, tuple(im.affine.ravel().tolist()))))
    require(next(m.value for m in stats.metrics if m.metric_id == "region_count") == 34305,
            "Incorrect statistics")
    project = folder / "sample.piriview"
    QFileDialog.getSaveFileName = lambda *a, **k: (str(project), "")
    QFileDialog.getOpenFileName = lambda *a, **k: (str(project), "")
    require(w.project_actions.save(), "Project save failed")
    w.project_actions._review = lambda *a: QMessageBox.StandardButton.Discard
    w.project_actions.open()
    require(c.projects.path == str(project) and c.imaging.fusion_descriptor(result.dataset_id) is not None,
            "Project restoration failed")
    w._departure_reviewed = True
    w.close()
    print("Local startup, Help, NIfTI, labels, fusion, statistics and project round trip passed")


if __name__ == "__main__":
    import sys
    folder = Path(sys.argv[1]).resolve()
    data(folder)
    dicom(folder)
    print("Synthetic files and plain/RLE DICOM passed", flush=True)
    viewer(folder)
