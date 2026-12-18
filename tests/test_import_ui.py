import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtCore import Qt, QItemSelectionModel
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QFileDialog, QInputDialog, QDialogButtonBox, QLabel

from piriview.app.importing import ImportChoice, ImportRole
from piriview.core.slab import SlabMode, SlabSettings
from piriview.ui.background import run_import_task
from piriview.ui.collage import CollageLayout
from piriview.ui.import_dialog import GeometryReviewDialog, ImportReviewDialog, ImportPreviewDialog
from piriview.ui.main_window import MainWindow
from test_file_import import write_nifti, open_images


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def viewer(app, monkeypatch):
    def unexpected_warning(parent, title, message):
        pytest.fail(f"Unexpected dialog: {title}: {message}")
    monkeypatch.setattr(QMessageBox, "warning", unexpected_warning)
    window = MainWindow()
    window.show()
    app.processEvents()
    yield window
    window.close()
    window.deleteLater()
    app.processEvents()


def prepare_masks(window, tmp_path):
    image_path = write_nifti(tmp_path / "reference.nii")
    labels = np.zeros((3, 4, 5), dtype=np.int16)
    labels[1:, 1:, 1:] = 7
    mask_path = write_nifti(tmp_path / "seg.nii", labels)
    scan = window.controller.scan_import([image_path, mask_path])
    image, mask = scan.candidates
    return scan, (ImportChoice(image.key, ImportRole.IMAGE),
                  ImportChoice(mask.key, ImportRole.SEGMENTATION, image.key, True))


def test_file_and_directory_menu_and_review_roles_targets(app, viewer, tmp_path):
    actions = viewer.menuBar().actions()[0].menu().actions()
    assert [action.text() for action in actions if not action.isSeparator()] == [
        "Open…", "Open Project…", "Save Project", "Save Project As…", "Export images and segmentations…", "Batch Workspace…", "Open Assignment…"]
    assert actions[0].shortcut().toString() == "Ctrl+O"
    open_images(viewer.controller, [write_nifti(tmp_path / "existing.nii")])
    scan, choices = prepare_masks(viewer, tmp_path)
    before = viewer.navigation.snapshot()
    dialog = ImportReviewDialog(viewer.controller, scan, viewer)
    dialog.show()
    app.processEvents()
    assert dialog.mode.currentData() is False
    dialog.roles[1].setCurrentIndex(dialog.roles[1].findData(ImportRole.SEGMENTATION))
    assert dialog.targets[1].isEnabled()
    existing = viewer.controller.series_catalog()[0].dataset_id
    assert dialog.targets[1].findData(existing) == -1
    assert dialog.targets[1].findData(dialog.EXISTING) >= 0  # explicit picker, no old images listed
    dialog.targets[1].setCurrentIndex(dialog.targets[1].findData(scan.candidates[0].key))
    assert dialog.geometry_buttons[1].isHidden()  # routine GEOM-A match stays unobtrusive
    dialog.reviewed.setChecked(True)
    assert dialog.choices()[1].target_id == scan.candidates[0].key
    assert dialog.choices()[1].reviewed
    dialog.mode.setCurrentIndex(1)
    assert dialog.targets[1].findData(dialog.EXISTING) == -1 and not dialog.reviewed.isChecked()
    assert viewer.navigation.snapshot() == before
    dialog.reject()
    dialog.deleteLater()


def test_preview_all_planes_cancel_and_commit_do_not_move_live_views(app, viewer, tmp_path):
    scan, choices = prepare_masks(viewer, tmp_path)
    prepared = viewer.controller.prepare_import(scan, choices, replace_workspace=True)
    before = viewer.navigation.snapshot()
    preview = ImportPreviewDialog(viewer.controller, prepared, viewer)
    preview.show()
    app.processEvents()
    for axis in range(3):
        preview.orientation_combo.setCurrentIndex(axis)
        preview.slider.setValue(1)
        app.processEvents()
        frame = preview.session.frame(0)
        assert frame.plane.slice_index == 1 and frame.label_planes
        assert not preview.viewport.image_label.pixmap().isNull()
    assert viewer.navigation.snapshot() == before
    assert not viewer.controller.series_catalog()
    preview.reject()
    preview.deleteLater()
    viewer.controller.commit_import(prepared)
    viewer.controller.assign_series_to_cell(scan.candidates[0].key, cell_id=0)
    viewer.tool_palettes.buttons["segment"].click()
    app.processEvents()
    assert viewer.segment_controls.isVisible()
    item = viewer.segment_controls.tree.topLevelItem(0).child(0)
    assert item.text(0) == "7: Label 7"
    item.setCheckState(0, Qt.CheckState.Unchecked)
    assert not viewer.controller.viewport_frame(0).label_planes[0].labels[0].visible


def test_retained_image_only_preview_renders_and_cancel_keeps_workspace(app, viewer, tmp_path):
    path = write_nifti(tmp_path / "image.nii.gz")
    existing = open_images(viewer.controller, [path])
    identity = existing.descriptors[0].dataset_id
    viewer.controller.assign_series_to_cell(identity, cell_id=0)
    viewer.controller.set_window_level(0, 12, 22)
    before = viewer.navigation.snapshot()
    catalog = viewer.controller.series_catalog()
    revision = viewer.controller.imaging.catalog_revision
    scan = viewer.controller.scan_import([path])
    prepared = viewer.controller.prepare_import(scan,
        (ImportChoice(scan.candidates[0].key, ImportRole.IMAGE, reviewed=True),), replace_workspace=False)
    preview = ImportPreviewDialog(viewer.controller, prepared, viewer)
    preview.show()
    app.processEvents()
    assert preview.series_combo.count() == 1 and preview.series_combo.currentData() == identity
    for axis in range(3):
        preview.orientation_combo.setCurrentIndex(axis)
        preview.slider.setValue(1)
        app.processEvents()
        assert not preview.viewport.image_label.pixmap().isNull()
        assert not preview.session.frame(0).label_planes
    preview.reject()
    preview.deleteLater()
    app.processEvents()
    assert viewer.navigation.snapshot() == before
    assert viewer.controller.series_catalog() == catalog
    assert viewer.controller.imaging.catalog_revision == revision


def test_replace_resets_ui_hidden_cells_dividers_and_segments(app, viewer, tmp_path):
    scan, choices = prepare_masks(viewer, tmp_path)
    viewer.controller.commit_import(viewer.controller.prepare_import(scan, choices, replace_workspace=True))
    identity = scan.candidates[0].key
    for cell in (0, 3):
        viewer.controller.assign_series_to_cell(identity, cell_id=cell)
    viewer.controller.select_cell(3)
    viewer.controller.set_orientation(3, "coronal")
    viewer.controller.set_slab(3, SlabSettings(SlabMode.MIP, 30))
    viewer.wl_tool_button.setChecked(True)
    viewer.locator_checkbox.setChecked(True)
    viewer.layout_buttons.setCurrentIndex(viewer.layout_buttons.findData(CollageLayout.PAIR))
    viewer.tools_scroll.verticalScrollBar().setValue(100)
    open_images(viewer.controller, [write_nifti(tmp_path / "replacement.nii")], replace_workspace=True)
    app.processEvents()
    assert viewer.workspace.mode == CollageLayout.GRID
    assert viewer.navigation.visible_cell_ids() == (0, 1, 2, 3)
    assert viewer.navigation.active_cell_id() == 0
    assert all(not viewer.navigation.state(cell).assigned for cell in range(4))
    assert not viewer.wl_tool_button.isChecked() and not viewer.locator_checkbox.isChecked()
    assert viewer.orientation_buttons.currentData() == "axial"
    assert viewer.segment_controls.isVisible()
    assert not viewer.segment_controls.tree.isVisible()
    assert not viewer.controller.segmentation.maps()
    assert viewer.tools_scroll.verticalScrollBar().value() == 0
    assert viewer.series_list.count() == 1


def test_add_keeps_layout_display_and_provides_scalar_windowing(app, viewer, tmp_path):
    prepared = open_images(viewer.controller, [write_nifti(tmp_path / "first.nii")])
    identity = prepared.descriptors[0].dataset_id
    viewer.controller.assign_series_to_cell(identity, cell_id=0)
    viewer.controller.set_window_level(0, 12, 22)
    viewer.layout_buttons.setCurrentIndex(viewer.layout_buttons.findData(CollageLayout.SINGLE))
    before = viewer.navigation.snapshot()
    open_images(viewer.controller, [write_nifti(tmp_path / "second.nii")])
    app.processEvents()
    assert viewer.navigation.snapshot() == before
    assert viewer.workspace.mode == CollageLayout.SINGLE
    assert viewer.wl_tool_button.isEnabled() and viewer.wl_reset_button.isEnabled()
    assert viewer.wl_preset_combo.isEnabled()  # display presets do not infer CT/HU


def test_background_decode_returns_errors_without_touching_workspace(app, viewer):
    assert run_import_task(viewer, "Synthetic decode", lambda: 17) == 17
    def failure():
        raise ValueError("synthetic decode error")
    with pytest.raises(ValueError, match="synthetic decode"):
        run_import_task(viewer, "Synthetic decode failure", failure)
    assert not viewer.controller.series_catalog()


def test_review_prepare_cancel_returns_to_review_then_explicit_accept(app, viewer, tmp_path, monkeypatch):
    scan, choices = prepare_masks(viewer, tmp_path)
    review = ImportReviewDialog(viewer.controller, scan, viewer)
    review.roles[1].setCurrentIndex(review.roles[1].findData(ImportRole.SEGMENTATION))
    review.targets[1].setCurrentIndex(review.targets[1].findData(scan.candidates[0].key))
    review.reviewed.setChecked(True)
    monkeypatch.setattr(ImportPreviewDialog, "exec", lambda self: QDialog.DialogCode.Rejected)
    review._prepare()
    assert review.prepared is None and not viewer.controller.series_catalog()
    monkeypatch.setattr(ImportPreviewDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    review._prepare()
    assert review.prepared is not None and not viewer.controller.series_catalog()
    review.deleteLater()


def test_geometry_review_preview_does_not_mutate_choice_or_live_workspace(app, viewer, monkeypatch):
    from piriview.imaging.segmentation_geometry import assess_segmentation_geometry
    from test_segmentation_geometry import permuted_source, reference

    _, source = permuted_source((2, 1, 0), ("Z",))
    assessment = assess_segmentation_geometry(source, reference(), "image",
        evidence=("reviewed manual reference selection",))
    image = ImportChoice("image", ImportRole.IMAGE)
    original = ImportChoice("mask", ImportRole.SEGMENTATION, "image", True)
    other = ImportChoice("other-mask", ImportRole.SEGMENTATION, "image", True)

    class DraftSession:
        replace_workspace = False
        scan = object()
        def geometry_assessment(self, identity):
            assert identity == "mask"
            return assessment
        def choices(self):
            return (image, original, other)

    captured = []
    prepared = type("Prepared", (), {"replace_workspace": False})()
    monkeypatch.setattr(viewer.controller, "prepare_import",
        lambda scan, choices, replace_workspace, cancel=None: captured.extend(choices) or prepared)

    class Preview:
        def __init__(self, controller, value, parent, association_review=False):
            assert value is prepared and association_review
        def exec(self):
            return QDialog.DialogCode.Rejected
        def deleteLater(self):
            pass

    monkeypatch.setattr("piriview.ui.import_dialog.ImportPreviewDialog", Preview)
    before = (viewer.controller.series_catalog(), viewer.controller.segmentation.maps())
    dialog = GeometryReviewDialog(viewer.controller, DraftSession(), "mask", viewer)
    assert "Axes appear reordered" in dialog.findChild(QLabel).text()
    dialog.options.setCurrentIndex(1)
    dialog._preview()
    assert original.geometry_decision is None
    assert captured[0].candidate_id == "image" and captured[0].reviewed
    assert captured[1].geometry_decision == assessment.candidates[0].candidate_id
    assert captured[2].candidate_id == "other-mask" and captured[2].role == ImportRole.IGNORE
    assert (viewer.controller.series_catalog(), viewer.controller.segmentation.maps()) == before
    dialog.reject()
    dialog.deleteLater()


def test_open_opens_empty_batch_before_any_file_picker(app, viewer, monkeypatch):
    opened = []
    def inspect_dialog(dialog):
        opened.append(dialog)
        assert not dialog.scan.candidates
        assert dialog.add_files_button.isEnabled() and dialog.add_folder_button.isEnabled()
        assert not dialog.buttons.button(QDialogButtonBox.StandardButton.Ok).isEnabled()
        return QDialog.DialogCode.Rejected
    monkeypatch.setattr(ImportReviewDialog, "exec", inspect_dialog)
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *args: pytest.fail("File picker opened before batch window"))
    viewer.menuBar().actions()[0].menu().actions()[0].trigger()
    assert len(opened) == 1 and not viewer.controller.series_catalog()


def test_add_files_folder_remove_clear_and_bulk_roles_preserve_workspace(app, viewer, tmp_path, monkeypatch):
    from test_import_batch import make_pair
    existing = open_images(viewer.controller, [write_nifti(tmp_path / "existing.nii")])
    viewer.controller.assign_series_to_cell(existing.descriptors[0].dataset_id, cell_id=0)
    before = viewer.navigation.snapshot()
    pair = make_pair(tmp_path / "batch")
    dialog = ImportReviewDialog(viewer.controller, parent=viewer)
    dialog.show()
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *args: ([str(pair[0])], ""))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: str(tmp_path / "batch"))
    dialog.add_files_button.click()
    assert len(dialog.scan.candidates) == 1
    dialog.add_folder_button.click()
    assert len(dialog.scan.candidates) == 2
    dialog.table.selectRow(1)
    dialog._set_selected_role(dialog.bulk_role.findData(ImportRole.SEGMENTATION.value))
    assert dialog.choices()[1].target_id == dialog.scan.candidates[0].key
    assert "Suggested" in dialog.table.item(1, 3).text()
    dialog.reviewed.setChecked(True)
    dialog.add_folder_button.click()  # duplicates cannot reset the mask's role
    assert len(dialog.scan.candidates) == 2 and dialog.choices()[1].role == ImportRole.SEGMENTATION
    assert not dialog.reviewed.isChecked()
    dialog.table.selectRow(0)
    dialog.remove_button.click()
    assert len(dialog.scan.candidates) == 1
    assert dialog.choices()[0].target_id is None
    assert "Needs selection" in dialog.table.item(0, 3).text()
    dialog.clear_button.click()
    assert not dialog.scan.candidates and not dialog.scan.issues
    assert not dialog.buttons.button(QDialogButtonBox.StandardButton.Ok).isEnabled()
    assert viewer.navigation.snapshot() == before and len(viewer.controller.series_catalog()) == 1
    dialog.reject()
    dialog.deleteLater()


def test_explicit_existing_picker_cancel_select_and_replace(app, viewer, tmp_path, monkeypatch):
    from test_import_batch import make_pair
    image, mask = make_pair(tmp_path)
    existing = open_images(viewer.controller, [image]).descriptors[0].dataset_id
    dialog = ImportReviewDialog(viewer.controller, viewer.controller.scan_import([mask]), viewer)
    dialog.roles[0].setCurrentIndex(dialog.roles[0].findData(ImportRole.SEGMENTATION.value))
    assert dialog.choices()[0].target_id == ""
    assert dialog.targets[0].findData(existing) == -1
    monkeypatch.setattr(QInputDialog, "getItem", lambda *args: ("", False))
    dialog.targets[0].setCurrentIndex(dialog.targets[0].findData(dialog.EXISTING))
    assert dialog.choices()[0].target_id == ""
    monkeypatch.setattr(QInputDialog, "getItem", lambda *args: (args[3][0], True))
    dialog.targets[0].setCurrentIndex(dialog.targets[0].findData(dialog.EXISTING))
    assert dialog.choices()[0].target_id == existing
    assert "Already open" in dialog.targets[0].currentText()
    dialog.reviewed.setChecked(True)
    dialog.mode.setCurrentIndex(1)
    assert dialog.choices()[0].target_id is None and not dialog.reviewed.isChecked()
    assert dialog.targets[0].findData(existing) == dialog.targets[0].findData(dialog.EXISTING) == -1
    dialog.reject()
    dialog.deleteLater()


def test_multirow_roles_ignore_and_remove_are_separate(app, viewer, tmp_path):
    from test_import_batch import make_pair
    paths = (*make_pair(tmp_path / "first"), *make_pair(tmp_path / "second", case="Case-022"))
    dialog = ImportReviewDialog(viewer.controller, viewer.controller.scan_import(paths), viewer)
    select = dialog.table.selectionModel()
    select.clearSelection()
    flags = QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
    for row in (1, 3):
        select.select(dialog.table.model().index(row, 0), flags)
    dialog._set_selected_role(dialog.bulk_role.findData(ImportRole.SEGMENTATION.value))
    assert all(dialog.choices()[row].role == ImportRole.SEGMENTATION for row in (1, 3))
    assert all(dialog.choices()[row].target_id for row in (1, 3))
    dialog._set_selected_role(dialog.bulk_role.findData(ImportRole.IGNORE.value))
    assert len(dialog.scan.candidates) == 4
    assert all(dialog.choices()[row].role == ImportRole.IGNORE for row in (1, 3))
    dialog.remove_button.click()
    assert len(dialog.scan.candidates) == 2
    dialog.reject()
    dialog.deleteLater()
