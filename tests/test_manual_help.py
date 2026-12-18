"""Reader and canonical-content regression checks."""
import importlib.util
import json
from pathlib import Path
import socket
import re
import posixpath

import pytest
from PySide6.QtCore import QTimer, Qt, QUrl
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import QApplication, QMainWindow, QScrollArea

from piriview.ui import help as ui
from piriview.ui.theme import application_theme

ROOT = Path(__file__).resolve().parents[1]


def tool(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools/manual" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_catalogue_links_and_topics():
    tool("check").check()
    assert ui.topic_page("future-key") == ui.GUIDE
    assert ui.topic_page("measure") == "docs/manual/measure.md"
    assert all(not ui.read_figure(name).isNull() for name in ui.FIGURES)
    with pytest.raises(FileNotFoundError):
        ui.read_figure("../../outside")
    for path in [ui.GUIDE, "FAQ.md", *ui.BY_PATH]:
        for link in re.findall(r"\]\(([^)]+)\)", ui.read_page(path)):
            if not link.startswith("https://"):
                key = posixpath.normpath(posixpath.join(posixpath.dirname(path), link))
                assert key in ui.PAGES or key.startswith("docs/assets/manual/"), (path, key)


@pytest.fixture
def reader(monkeypatch):
    def offline(*args):
        pytest.fail("The local reader attempted external access")
    monkeypatch.setattr(socket, "getaddrinfo", offline)
    monkeypatch.setattr(socket.socket, "connect", offline)
    monkeypatch.setattr(ui.QDesktopServices, "openUrl", offline)
    app = QApplication.instance() or QApplication([])
    parent = QMainWindow()
    parent.show()
    dialog = ui.HelpDialog(parent, ui.GUIDE)
    dialog.show()
    app.processEvents()
    yield dialog
    dialog.close()
    parent.close()
    parent.deleteLater()
    app.processEvents()


def search(reader, query, page):
    reader.global_search.setText(query)
    reader.show_results()
    for i in range(reader.tree.topLevelItemCount()):
        item = reader.tree.topLevelItem(i)
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if data and data[0] == page:
            reader.choose(item)
            assert reader.page == page
            return
    pytest.fail("No matching result for " + query)


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_offline_navigation_and_scale(reader, theme):
    manager = application_theme()
    previous = manager.choice
    try:
        manager.apply(theme)
        reader.resize(470, 370)
        reader.browse.click()
        QApplication.processEvents()
        assert reader.tree.isVisible()
        assert reader.width() <= 490
        groups = [reader.tree.topLevelItem(i) for i in range(reader.tree.topLevelItemCount())]
        quick = next(g for g in groups if g.toolTip(0) == "Quick Start")
        quick.setExpanded(True)
        reader.choose(quick.child(0))
        assert reader.page == ui.topic_page("start")
        reader.follow_link(QUrl("finish.md"))
        assert reader.page == ui.topic_page("finish")
        reader.back.click()
        assert reader.page == ui.topic_page("start")
        reader.forward.click()
        assert reader.page == ui.topic_page("finish")
        reader.back.click()
        reader.follow_link(QUrl("topic:distance"))
        assert not reader.forward.isEnabled()
        search(reader, "magnify", ui.topic_page("navigate"))
        assert reader.reader.textCursor().selectedText().lower() == "zoom"
        search(reader, "60 mm", ui.topic_page("distance"))
        search(reader, "Anaconda", "FAQ.md")
        assert reader.reader.textCursor().selectedText() == "Anaconda"
        search(reader, "A fresh conversion", "FAQ.md")
        assert reader.reader.textCursor().selectedText() == "A fresh conversion"
        for phrase, key in (("single reconstructed series", "singlemap"), ("reformat", "planes"), ("CT+CT", "ctpair"),
                            ("live wire", "magnetic"), ("7.875", "square"), ("jaccard", "agreement"),
                            ("erosion", "sizechange"), ("voxel count", "counts"),
                            ("reassignment", "transfer"),
                            ("turntable", "writefilm"), ("heat map", "spectrum"),
                            ("cube", "orbit"), ("mesh simplification", "triangles"),
                            ("19,722", "postcheck"), ("libx264", "filmfail"),
                            ("snapshot image", "png"), ("rotation center", "pivot"),
                            ("centerline", "vessels"), ("stenosis percentage", "lossv"),
                            ("d_eq", "diamgraph"), ("curved planar reconstruction", "vessels"),
                            ("segmentation-guided", "maskroute"), ("seed radius", "smart")):
            search(reader, phrase, ui.topic_page(key))
            assert reader.reader.textCursor().selectedText()
        reader.follow_link(QUrl("grow.md"))
        assert reader.page == ui.topic_page("grow")
        reader.back.click()
        assert reader.page == ui.topic_page("smart")
        reader.global_search.setText("unmatchable-901203")
        reader.show_results()
        assert "No results" in reader.tree.topLevelItem(0).toolTip(0)
        reader.global_search.clear()
        assert reader.tree.topLevelItemCount() > 2
    finally:
        manager.apply(previous)


def test_images_enlargement_and_recovery(reader, monkeypatch):
    reader.show_page(ui.topic_page("paint"))
    QApplication.processEvents()
    doc = reader.reader.document()
    image = doc.resource(QTextDocument.ResourceType.ImageResource, QUrl("picture:paint"))
    assert not image.isNull()
    assert "Enlarge figure" in doc.toPlainText() and "PVIMAGE" not in doc.toPlainText()
    sizes = []

    def close_image():
        dialog = QApplication.activeModalWidget()
        label = dialog.findChild(QScrollArea).widget()
        sizes.append(label.pixmap().size())
        dialog.accept()

    QTimer.singleShot(0, close_image)
    reader.follow_link(QUrl("figure:paint"))
    assert sizes == [image.size()]
    with monkeypatch.context() as patch:
        def missing(name):
            raise FileNotFoundError(name)
        patch.setattr(ui, "read_figure", missing)
        reader.show_page(ui.topic_page("measure"))
        assert "Figure unavailable" in reader.reader.toPlainText()
    reader.show_page(ui.topic_page("measure"))
    assert "Enlarge figure" in reader.reader.toPlainText()


def test_case_physical_reference():
    import gzip
    import nibabel as nib
    import numpy as np
    data = tool("dataset").tutorial()
    reference = json.loads(data["Reference.json"])
    volumes = {name.split(".")[0]: nib.Nifti1Image.from_bytes(gzip.decompress(payload))
               for name, payload in data.items() if name.endswith(".nii.gz")}
    image = volumes["Thorax"]
    assert nib.aff2axcodes(image.affine) == ("L", "P", "S")
    assert image.header.get_xyzt_units()[0] == "mm"
    assert image.shape == (241, 201, 65)
    np.testing.assert_array_equal(image.header.get_zooms(), [1, 1, 2])
    points = np.argwhere(image.get_fdata() == 1200)
    physical = nib.affines.apply_affine(image.affine, points)
    np.testing.assert_array_equal(physical, [p["ras_mm"] for p in reference["landmarks"]])
    assert np.linalg.norm(physical[1]-physical[0]) == reference["distance_mm"] == 60
    for name in ("Regions", "Signal"):
        np.testing.assert_array_equal(image.affine, volumes[name].affine)
    np.testing.assert_array_equal(volumes["Regions"].dataobj, volumes["Offset"].dataobj)
    assert volumes["Offset"].affine[0, 3]-image.affine[0, 3] == 400
    assert np.bincount(np.asarray(volumes["Regions"].dataobj).ravel()).tolist()[1:] == [2693, 1017]
    for entry in reference["signal_peaks"]:
        assert volumes["Signal"].get_fdata()[tuple(entry["index"])] == entry["value"]


def test_tutorial_reader_inputs_and_plane_references():
    from io import BytesIO
    import gzip
    import hashlib
    import nibabel as nib
    import numpy as np
    import pydicom
    from pydicom.uid import RLELossless

    data = tool("dataset").tutorial()
    for line in data["SHA256SUMS"].decode().splitlines():
        digest, key = line.split("  ")
        assert hashlib.sha256(data[key]).hexdigest() == digest

    def volume(stem):
        return nib.Nifti1Image.from_bytes(gzip.decompress(data[stem + ".nii.gz"])).get_fdata()

    ref = json.loads(data['Reference.json'])['signal_square']
    plane = volume('Signal')[57:62, 119:124, 32]
    assert plane.size == ref['count'] == ref['area_mm2'] == 25
    np.testing.assert_allclose([plane.mean(), plane.std(), plane.min(), plane.max()],
                               [ref['mean'], ref['population_sd'], ref['minimum'], ref['maximum']])
    large = volume('Regions')[:, :, 32] == 1
    base = volume('Thorax')[:, :, 32]
    samples = base[large]
    assert samples.size == 305 and (samples.min(), samples.max()) == (82, 106)
    np.testing.assert_allclose([samples.mean(), samples.std()], [94.5081967213, 7.18017067])
    assert base[90, 63] == base[150, 63] == 1200

    def read(key):
        return pydicom.dcmread(BytesIO(data[key + '.dcm']))

    assert len([p for p in data if p.startswith('Study/')]) == 51
    assert [read('Study/Base/%02d' % i).ImagePositionPatient[2] for i in (1, 25)] == [24, -24]
    ct, second, pet = map(read, ['Study/Base/13', 'Study/Second/13', 'Study/Tracer/frames'])
    assert ct.FrameOfReferenceUID == second.FrameOfReferenceUID == pet.FrameOfReferenceUID
    assert second.file_meta.TransferSyntaxUID == RLELossless
    np.testing.assert_array_equal(ct.pixel_array.T - 1000, base)
    assert (second.pixel_array-ct.pixel_array)[121, 59] == 640
    assert pet.pixel_array.shape == (13, 101, 121)
    assert pet.PerFrameFunctionalGroupsSequence[7].PlanePositionSequence[0].ImagePositionPatient[2] == 4
    assert pet.pixel_array.max() * pet.RescaleSlope == 8


def test_segmentation_reference_and_metric_names(monkeypatch):
    from piriview.quantification.registry import definitions
    import gzip
    import nibabel as nib
    import numpy as np

    monkeypatch.syspath_prepend(str(ROOT / "tools/manual"))
    lab = tool("segmentation_case")
    data = lab.laboratory()

    def read(stem):
        return nib.Nifti1Image.from_bytes(gzip.decompress(data["Lab/" + stem + ".nii.gz"]))

    source, truth, shift = map(read, ("Field", "Truth", "Shift"))
    assert source.shape == truth.shape == shift.shape == (128, 96, 33)
    np.testing.assert_array_equal(source.affine, truth.affine)
    np.testing.assert_array_equal(truth.affine, shift.affine)
    assert abs(np.linalg.det(truth.affine[:3, :3])) == 2
    values, labels = source.get_fdata(), truth.get_fdata()
    ref = json.loads(data["Lab/Checks.json"])
    assert np.bincount(labels.astype(int).ravel()).tolist() == [391792, 400, 2047, 7710, 2047, 455, 1053]
    assert (labels[:, :, 16] == 1).sum() == 80
    ramp = values[labels == 1]
    np.testing.assert_array_equal(np.sort(ramp), np.repeat(np.arange(0, 100, 10), 40))
    assert ramp.mean() == 45 and ramp.var() == ref["labels"]["Ramp"]["population_variance"] == 825
    assert np.sum((labels == 1) & (shift.get_fdata() == 1)) == ref["ramp_shift"]["intersection"] == 320
    assert (values == 100).sum() == 2502
    assert (values[labels == 3] == 150).all()
    assert json.loads(lab.laboratory()["Lab/Checks.json"]) == ref
    reference = "\n".join(ui.read_page(ui.topic_page(key)) for key in
                          ("counts", "moments", "percentiles", "frequency", "dimensions", "surfacearea",
                           "rangefilter", "calibrated", "uptake", "agreement", "surfacescore"))
    assert not [d.label for d in definitions() if d.label not in reference]


def test_postprocessing_figures_against_independent_binary_operations(monkeypatch):
    import gzip
    import nibabel as nib
    import numpy as np
    from scipy import ndimage

    monkeypatch.syspath_prepend(str(ROOT / "tools/manual"))
    raw = tool("segmentation_case").laboratory()["Lab/Truth.nii.gz"]
    labels = nib.Nifti1Image.from_bytes(gzip.decompress(raw)).get_fdata()
    original = labels == 3
    x, y, z = np.ogrid[-2:3, -2:3, -1:2]
    ball = x*x + y*y + (2*z)**2 <= 4
    components, n = ndimage.label(original)
    sizes = np.bincount(components.ravel())
    assert n == 3 and sorted(sizes[1:]) == [1, 27, 7682]
    clean = original & (sizes[components] * 2 >= 60)
    results = [
        ndimage.binary_erosion(original, ball),
        ndimage.binary_dilation(original, ball),
        ndimage.binary_opening(original, ball),
        ndimage.binary_closing(original, ball),
        ndimage.gaussian_filter(original.astype(float), (2, 2, 1), mode="constant", truncate=3) >= .5,
        ndimage.binary_fill_holes(original),
        clean,
        components == 1 + np.argmax(sizes[1:]),
        ndimage.binary_fill_holes(clean),
    ]
    writable = original | (labels == 0)
    assert [int((m & writable).sum()) for m in results] == [
        4035, 12043, 7045, 7987, 7388, 7818, 7682, 7682, 7790]


def test_stage_reference_and_documented_results(monkeypatch):
    import gzip
    import hashlib
    import nibabel as nib
    import numpy as np
    from scipy import ndimage

    monkeypatch.syspath_prepend(str(ROOT / "tools/manual"))
    stage = tool("volume_case")
    files = stage.complete()
    assert files.items() >= stage.extended().items()
    checks = files["SHA256SUMS_3D"].decode().splitlines()
    assert len(checks) == len(files)-1
    for line in checks:
        digest, name = line.split("  ")
        assert hashlib.sha256(files[name]).hexdigest() == digest
    ref = json.loads(files["Stage/Checks.json"])

    def values(name):
        img = nib.Nifti1Image.from_bytes(gzip.decompress(files["Stage/"+name+".nii.gz"]))
        np.testing.assert_array_equal(img.affine, ref["nifti_ras_mm"])
        assert img.shape == (121, 97, 101) and img.header.get_xyzt_units()[0] == "mm"
        return np.asarray(img.dataobj)

    gradient, labels, chest, signal, pair = map(values, ("Gradient", "Shells", "Chest", "Flow", "Pair"))
    assert np.all(gradient == np.arange(121)[:, None, None])
    np.testing.assert_array_equal(np.bincount(labels.ravel())[1:], [69152, 9171, 13503, 10196, 771])
    assert ndimage.label(labels == 5)[1] == 3
    assert np.all(chest[pair != 0] < -700)
    assert pair.sum() == ref["lungs"] == 221502
    mask = (signal <= ref["cutoff"]) & (pair != 0)
    components, n = ndimage.label(mask)
    sizes = np.bincount(components.ravel())
    assert n == 4 and sorted(sizes[1:])[:2] == [7, 33]
    clean = mask & (sizes[components] >= 60)
    assert mask.sum() == ref["low"] == 19762
    assert clean.sum() == ref["low_after_removing_under_60_mm3"] == 19722
    assert all(f"{int(k):,}" in ui.read_page(ui.topic_page("postcheck"))
               for k in (mask.sum(), clean.sum(), pair.sum()-mask.sum(), pair.sum()-clean.sum()))


def test_vascular_reference_geometry_and_complete_archive(monkeypatch):
    import csv
    import gzip
    import hashlib
    import nibabel as nib
    import numpy as np

    monkeypatch.syspath_prepend(str(ROOT / "tools/manual"))
    lab = tool("vessel_case")
    files = lab.cumulative()
    previous = lab.complete()
    assert len(previous) == 81 and previous.items() <= files.items()
    checks = files["SHA256SUMS_VASC"].decode().splitlines()
    assert len(checks) == len(files)-1
    for line in checks:
        digest, name = line.split("  ")
        assert hashlib.sha256(files[name]).hexdigest() == digest
    report = json.loads(files["Vascular/Checks.json"])
    masks = {}
    for case, info in report.items():
        folder = "Vascular/" + case + "/"
        image, mask = [nib.Nifti1Image.from_bytes(gzip.decompress(
            files[folder + case + suffix + ".nii.gz"])) for suffix in ("", "Mask")]
        assert mask.shape == image.shape == tuple(info["shape_xyz"])
        np.testing.assert_array_equal(mask.affine, image.affine)
        np.testing.assert_allclose(image.affine, info["ras_affine"])
        masks[case] = np.asarray(mask.dataobj)
        assert np.count_nonzero(masks[case]) == info["voxels"]
        rows = list(csv.DictReader(files[folder+"Routes.csv"].decode().splitlines()))
        for route, length in info["lengths_mm"].items():
            points = [row for row in rows if row["route"] == route]
            xyz = np.array([[float(row[k]) for k in ("i","j","k")] for row in points])
            lps = np.array([[float(row[k]) for k in ("L_mm","P_mm","S_mm")] for row in points])
            np.testing.assert_allclose(nib.affines.apply_affine(image.affine,xyz)*[-1,-1,1],
                                       lps, atol=1e-5)
            assert np.all(masks[case][tuple(np.rint(xyz).astype(int).T)])
            assert float(points[-1]["distance_mm"]) == pytest.approx(length)
    # Continuous lengths from a dense polygonal approximation, independent of quadrature.
    z = np.linspace(0, 96, 100001)
    for name, x in [("Curve",17*np.sin(np.pi*z/96)),("Tortuous",11*np.sin(np.pi*z/24))]:
        assert np.hypot(np.diff(x), np.diff(z)).sum() == pytest.approx(report[name]["lengths_mm"]["axis"])
    assert report["Long"]["lengths_mm"]["axis"] == 570
    assert report["Aorta"]["voxels"] == 73993
    for case in ("Aorta","Focal"):
        for k,radius in [(56,5),(104,3)]:
            x,y = np.ogrid[-64:65,-64:65]
            np.testing.assert_array_equal(masks[case][:,:,k], x*x+y*y <= (2*radius)**2)
        assert report[case]["diameter_loss_pct"] == pytest.approx(100*(1-6/10))
        assert report[case]["area_loss_pct"] == pytest.approx(100*(1-(6/10)**2))
    broken = nib.Nifti1Image.from_bytes(gzip.decompress(files["Vascular/Focal/Gap.nii.gz"]))
    assert not np.any(np.asarray(broken.dataobj)[:,:,101:108])
    # Plane z = -0.75 x in LPS at mid-route. Integrate exact strips through
    # categorical voxels with 0.5 mm row pitch and oblique scale 1/0.8.
    oblique = masks["Oblique"]
    assert oblique[:,:,104].sum() == 389
    i,j,k = np.where(oblique)
    x,z = (i-64)*.5, (k-104)*.5
    span = np.minimum(x+.25, (.25-z)/.75) - np.maximum(x-.25, (-.25-z)/.75)
    area = np.maximum(0, span).sum()*.5/.8
    assert area == pytest.approx(77.6041666667)
    assert 2*np.sqrt(area/np.pi) == pytest.approx(9.94025623)


def test_pulmonary_help(reader):
    for query, key in (("pulmonary perfusion", "lungintro"), ("80,072", "sweep"),
                       ("percentage points", "lungchange"), ("masked pair", "lungmask"),
                       ("19,722", "chestrepeat"), ("factor of ten", "tenfold")):
        search(reader, query, ui.topic_page(key))
    reader.show_page(ui.topic_page('lungterms'))
    reader.follow_link(QUrl("../manual/lungstart.md"))
    assert reader.page == ui.topic_page("lungstart")
    assert reader.reader.toPlainText().count("\ufffc") == 1


def test_pulmonary_reference():
    import numpy as np
    lab = tool("lung_case")
    data = lab.arrays()
    report, expected = lab.references(data)
    study = report["cutoffs"]
    assert [r["defect"] for r in study.values()] == [571, 2546, 3061, 3565, 4067, 4649, 4649]
    assert all(r["total"] == 80072 for r in study.values())
    assert np.count_nonzero(data["Signal"][0] == 20) == 504
    assert np.array_equal(expected > 0, data["Sides"][0] > 0)
    assert sum(r["defect"] for r in report["sides"].values()) == 3565
    assert report["partial"]["total"] == 51129 and report["coarse"]["total"] == 74486
    assert report["later"]["defect"] == 1524 and report["later_clean"]["defect"] == 1572
    assert [report["operations"][op]["defect"] for op in lab.RUNS] == [
        1304, 6185, 2714, 3934, 3118, 3065, 3636, 3520, 2764, 3828, 3924]
    for r in report["operations"].values():
        assert r["defect"] + r["normal"] == 80072
        assert r["defect_ml"] + r["normal_ml"] == pytest.approx(160.144)


def test_batch_help(reader):
    for query, key in (("piribatch", "blockstudy"), ("0.50625", "blockfilter"),
                       ("Focus · value 7", "blockfocus"), ("0.812500", "blockmicro"),
                       ("one_surface_absent", "blocklimits"), ("per_slice.csv", "blocktables"),
                       ("Keep my work", "blockupdate"), ("output selector", "blockpredstats")):
        search(reader, query, ui.topic_page(key))
    search(reader, "Why is the Block average missing case C?", "FAQ.md")
    reader.show_page(ui.topic_page("blockmapping"))
    reader.follow_link(QUrl("blockfocus.md"))
    assert reader.page == ui.topic_page("blockfocus")
    assert reader.reader.toPlainText().count("\ufffc") == 2
    reader.back.click()
    assert reader.page == ui.topic_page("blockmapping")


def test_batch_reference_and_label_mapping():
    import gzip
    import nibabel as nib
    import numpy as np

    lab = tool("batch_case")
    data = lab.cohort()
    key = json.loads(data["Blocks/Checks.json"])

    def load(stem):
        return nib.Nifti1Image.from_bytes(gzip.decompress(data["Blocks/" + stem + ".nii.gz"]))

    for case, triple in zip("ABC", [(256, 64, 64), (40, 0, 0), (16, 0, 16)], strict=True):
        reference, test, source = (load(case + "/" + prefix + case) for prefix in ("Ref", "Test", "Signal"))
        np.testing.assert_array_equal(reference.affine, test.affine)
        np.testing.assert_array_equal(reference.affine, source.affine)
        np.testing.assert_allclose(reference.header.get_zooms(), [1, 1, 2])
        r, t = reference.get_fdata() == 1, test.get_fdata() == 7
        assert (np.sum(r & t), np.sum(t & ~r), np.sum(r & ~t)) == triple
        np.testing.assert_allclose(source.get_fdata()[r].mean(), key[case]["reference"]["mean"])
        assert key[case]["surface_dice"]["2"] == 1
    assert json.loads(data["Blocks/C/TestC_labels.json"])["labels"]["7"] == "Focus"
    mask = load("A/RefA").get_fdata() == 1
    signal = load("A/SignalA").get_fdata()
    filtered = signal[mask & (signal >= 100) & (signal <= 120)]
    assert (filtered.size, filtered.sum()) == (162, 17873)
    assert [load("Channels/" + k).get_fdata()[mask].mean() for k in ("First", "Second")] == [516.5, 1033]
    assert not np.array_equal(load("Challenges/Displaced").affine, load("A/RefA").affine)
    np.testing.assert_allclose(key["cohort"]["macro_dice"], 37 / 45)
    np.testing.assert_allclose(key["cohort"]["micro_dice"], 13 / 16)
    np.testing.assert_allclose(list(key["A"]["surface_dice"].values()), [512 / 896, 608 / 896, 1])


def test_twelve_case_worked_examples():
    lab = tool("cohort_case")
    study = json.loads(lab.inputs()["Batch/Checks.json"])
    assert len(study) == 12
    first = study["Case_001"]
    assert (first["tp"], first["fp"], first["fn"]) == (800, 100, 200)
    assert first["dice"] == pytest.approx(1600 / 1900)
    a, b = study["Case_004"], study["Case_005"]
    assert a["dice"] == b["dice"] == 0.8
    assert (a["hd95_mm"], b["hd95_mm"]) == (2, 4)
    assert (a["surface_dice"]["2"], b["surface_dice"]["2"]) == (1, 0.74)
    assert study["Case_006"]["recall"] is None
    assert study["Case_007"]["precision"] is None
    assert study["Case_008"]["dice"] == 1
    assert study["Case_008"]["surface_dice"] is None
    assert study["Case_011"]["code"] == 7
    assert [sum(c[k] for c in study.values()) for k in ("tp", "fp", "fn")] == [5749, 2838, 2938]


def test_batch_course_links(reader):
    search(reader, "Meet the twelve practice cases", ui.topic_page("study7503"))
    search(reader, "Batch glossary and exercise index", ui.topic_page("batchterms"))
    reader.show_page(ui.topic_page("batchterms"))
    reader.follow_link(QUrl("../manual/study9203.md"))
    assert reader.page == ui.topic_page("study9203")
    reader.show_page(ui.topic_page("study8305"))
    reader.follow_link(QUrl("blockmove.md"))
    assert reader.page == ui.topic_page("blockmove")
