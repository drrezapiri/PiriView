"""Palette isolation and display-only presets on imported images with masks."""

import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PIL import Image
from PySide6.QtCore import Qt

from piriview.app.importing import ImportChoice, ImportRole
from piriview.ui.collage import CollageLayout
from test_import_ui import app, viewer, prepare_masks
from test_file_import import open_images, write_nifti
from test_mpr_dicom import write_spatial_series
from test_pet_loading import write_pet_series


@pytest.mark.parametrize("mode", list(CollageLayout))
def test_palettes_preserve_navigation_canvas_and_gestures(app, viewer, tmp_path, mode):
    scan, choices = prepare_masks(viewer, tmp_path)
    viewer.controller.commit_import(viewer.controller.prepare_import(scan, choices, replace_workspace=True))
    viewer.controller.assign_series_to_cell(scan.candidates[0].key, cell_id=0)
    viewer.layout_buttons.setCurrentIndex(viewer.layout_buttons.findData(mode))
    viewer.crosshair_tool_button.setChecked(True)
    viewer.controller.select_crosshair(0, 1, 1)
    viewer.locator_checkbox.setChecked(True)
    app.processEvents()
    before = viewer.navigation.snapshot()
    canvas_rect = viewer.viewports[0].image_label.geometry()
    canvas_origin = viewer.viewports[0].image_label.mapToGlobal(canvas_rect.topLeft())
    events = []
    viewer.controller.subscribe(events.append)
    for key, button in viewer.tool_palettes.buttons.items():
        previous = viewer.tool_palettes.current_key()
        button.click()
        app.processEvents()
        if key in ('batch', 'workspace'):
            assert button.isHidden()  # live-review/contextual pages need an active owner
            assert viewer.tool_palettes.current_key() == previous
        else:
            assert viewer.tool_palettes.current_key() == key
        assert sum(b.isChecked() for b in viewer.tool_palettes.buttons.values()) == 1
        assert viewer.navigation.snapshot() == before
        assert viewer.viewports[0].image_label.geometry() == canvas_rect
        assert viewer.viewports[0].image_label.mapToGlobal(canvas_rect.topLeft()) == canvas_origin
        assert viewer.crosshair_tool_button.isChecked() and viewer.locator_checkbox.isChecked()
    assert not events
    assert viewer.tool_palettes.pages["ai"].widget() is viewer.ai_palette
    assert not viewer.ai_palette.run_button.isEnabled()
    viewer.tool_palettes.buttons["segment"].click()
    app.processEvents()
    tree = viewer.segment_controls.tree
    assert tree.height() >= tree.minimumHeight()
    assert tree.viewport().rect().contains(tree.visualItemRect(tree.topLevelItem(0).child(0)))
    assert not viewer.wl_preset_combo.isVisible()
    assert not viewer.fusion_button.isVisible()
    assert viewer.segment_controls.tree.topLevelItemCount() == 1
    item = viewer.segment_controls.tree.topLevelItem(0).child(0)
    viewer.segment_controls.tree.setCurrentItem(item)
    item.setCheckState(0, Qt.CheckState.Unchecked)
    assert viewer.segment_controls.tree.currentItem() is item
    assert item.checkState(0) == Qt.CheckState.Unchecked
    assert viewer.segment_controls.tree.topLevelItem(0).isExpanded()
    assert not viewer.controller.segmentation.maps()[0].labels[0].visible
    if len(mode.cell_ids) > 1:
        viewer.controller.select_cell(1)
        app.processEvents()
        assert viewer.tool_palettes.current_key() == "segment"
        assert viewer.segment_controls.empty_label.isVisible()
        assert not viewer.segment_controls.tree.isVisible()
        assert viewer.tool_palettes.target_label.text() == "Selected cell: View 2"


@pytest.mark.parametrize("source", ["nifti", "dicom"])
def test_ct_presets_with_segmentation_change_only_addressed_display(app, viewer, tmp_path, source):
    if source == "nifti":
        image_path = write_nifti(tmp_path / "CT.nii", np.arange(60, dtype=np.int16).reshape(3, 4, 5) * 30 - 1000)
        mask_path = write_nifti(tmp_path / "seg.nii", np.ones((3, 4, 5), dtype=np.uint8))
    else:
        image_path = tmp_path / "dicom"
        write_spatial_series(image_path)
        affine = np.diag([-.5, -2, 4, 1])
        affine[:3, 3] = [-10, -20, 30]
        mask_path = write_nifti(tmp_path / "seg.nii", np.ones((5, 4, 3), dtype=np.uint8), affine)
    scan = viewer.controller.scan_import([image_path, mask_path])
    mask = next(item for item in scan.candidates if item.name == "seg.nii")
    image = next(item for item in scan.candidates if item.key != mask.key)
    prepared = viewer.controller.prepare_import(scan, (
        ImportChoice(image.key, ImportRole.IMAGE, reviewed=True),
        ImportChoice(mask.key, ImportRole.SEGMENTATION, image.key, True),
    ), replace_workspace=True)
    viewer.controller.commit_import(prepared)
    for cell in (0, 1):
        viewer.controller.assign_series_to_cell(image.key, cell_id=cell)
        viewer.controller.set_scroll_sync_member(cell, True)
    viewer.controller.set_scroll_sync_enabled(True)
    viewer.controller.select_cell(0)
    peer = viewer.navigation.state(1).snapshot()
    loaded = viewer.imaging.loaded_dataset(image.key)
    pixels = loaded.volume.copy()
    modality = loaded.modality
    labelmap = viewer.controller.segmentation.maps()[0]
    masks = labelmap.values.copy()
    initial = viewer.controller.window_level_for_cell(0)
    for orientation, preset, expected in (
        ("axial", "Lung", (-600, 1500)),
        ("coronal", "Bone", (300, 2000)),
        ("sagittal", "Soft Tissue", (50, 400)),
    ):
        viewer.controller.set_orientation(0, orientation)
        app.processEvents()
        assert viewer.wl_preset_combo.isEnabled()
        viewer.wl_preset_combo.setCurrentText(preset)
        viewer.wl_preset_combo.textActivated.emit(preset)
        assert viewer.controller.window_level_for_cell(0) == expected
        assert viewer.wl_preset_combo.currentText() == preset
        assert viewer.controller.viewport_frame(0).label_planes
        assert viewer.navigation.state(1).snapshot() == peer
    viewer.wl_reset_button.click()
    assert viewer.controller.window_level_for_cell(0) == initial
    assert loaded.modality == modality == ("IMAGE" if source == "nifti" else "CT")
    np.testing.assert_array_equal(loaded.volume, pixels)
    np.testing.assert_array_equal(labelmap.values, masks)


@pytest.mark.parametrize("kind", ["mask", "color", "pet", "empty"])
def test_presets_remain_unavailable_without_a_scalar_window(app, viewer, tmp_path, kind):
    if kind == "mask":
        scan = viewer.controller.scan_import([write_nifti(tmp_path / "mask.nii", np.ones((3, 4, 5), dtype=np.uint8))])
        prepared = viewer.controller.prepare_import(scan, (ImportChoice(scan.candidates[0].key, ImportRole.SEGMENTATION),), replace_workspace=True)
        viewer.controller.commit_import(prepared)
    elif kind == "color":
        path = tmp_path / "rgb.png"
        Image.new("RGB", (12, 12), (23, 57, 82)).save(path)
        open_images(viewer.controller, [path])
    elif kind == "pet":
        write_pet_series(tmp_path / "pet")
        open_images(viewer.controller, [tmp_path / "pet"])
    if kind != "empty":
        viewer.controller.assign_series_to_cell(viewer.controller.series_catalog()[0].dataset_id, cell_id=0)
    before = viewer.navigation.snapshot()
    assert not viewer.wl_preset_combo.isEnabled()
    assert not viewer.controller.apply_ct_window_preset(0, "Lung")
    assert viewer.navigation.snapshot() == before


def test_add_preserves_palette_and_replace_resets_all_palette_scrolls(app, viewer, tmp_path):
    viewer.resize(1100, 650)
    app.processEvents()
    view_scroll = viewer.tool_palettes.scroll_area("measure")
    view_scroll.widget().setMinimumHeight(1500)
    viewer.tool_palettes.buttons["measure"].click()
    app.processEvents()
    view_scroll.verticalScrollBar().setValue(view_scroll.verticalScrollBar().maximum())
    offset = view_scroll.verticalScrollBar().value()
    assert offset > 0
    viewer.tool_palettes.buttons["segment"].click()
    open_images(viewer.controller, [write_nifti(tmp_path / "first.nii")])
    app.processEvents()
    assert viewer.tool_palettes.current_key() == "segment"
    assert view_scroll.verticalScrollBar().value() == offset
    viewer.tool_palettes.buttons["measure"].click()
    app.processEvents()
    assert view_scroll.verticalScrollBar().value() == offset
    viewer.tool_palettes.buttons["stats"].click()
    open_images(viewer.controller, [write_nifti(tmp_path / "second.nii")], replace_workspace=True)
    app.processEvents()
    assert viewer.tool_palettes.current_key() == "segment"
    assert all(page.verticalScrollBar().value() == 0 for page in viewer.tool_palettes.pages.values())
