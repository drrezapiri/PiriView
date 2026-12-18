from test_import_ui import app, viewer, prepare_masks
from piriview.three_d.process import ProcessStatus


def test_loaded_3d_button_packages_segmentation_and_preserves_live_owner(app, viewer, tmp_path, monkeypatch):
    scan, choices = prepare_masks(viewer, tmp_path)
    viewer.controller.commit_import(viewer.controller.prepare_import(scan, choices, replace_workspace=True))
    before = viewer.navigation.snapshot()
    mask = viewer.controller.segmentation.maps()[0].values.copy()
    panel = viewer.three_d_controls
    events = []
    monkeypatch.setattr(panel.process, 'start', lambda scene=None: events.append(scene))
    monkeypatch.setattr(panel.process, 'stop', lambda: events.append('stop'))
    monkeypatch.setattr(panel.process, 'poll', lambda: ProcessStatus())
    viewer.tool_palettes.select('3d'); app.processEvents()
    assert panel.open_button.isVisible() and panel.open_button.isEnabled()
    assert panel.open_button.accessibleName() and not panel.open_button.icon().isNull()
    panel.open_button.click()
    assert len(events) == 1 and events[0].state.segmentation_id == viewer.controller.segmentation.maps()[0].segmentation_id
    assert events[0].image_values is not None
    monkeypatch.setattr(panel.process, 'poll', lambda: ProcessStatus(True, True, 'Synthetic scene ready'))
    panel.refresh()
    assert panel.close_button.isEnabled() and not panel.open_button.isEnabled()
    viewer.close()
    assert events[-1] == 'stop'
    assert viewer.navigation.snapshot() == before
    import numpy as np
    np.testing.assert_array_equal(viewer.controller.segmentation.maps()[0].values, mask)


def test_3d_palette_launches_without_duplicate_adjustments(app, viewer, tmp_path, monkeypatch):
    scan, choices = prepare_masks(viewer, tmp_path)
    viewer.controller.commit_import(viewer.controller.prepare_import(scan, choices, replace_workspace=True))
    panel = viewer.three_d_controls; panel.refresh_options(); app.processEvents()
    from PySide6.QtWidgets import QComboBox, QSlider, QDoubleSpinBox
    assert panel.segmentation_combo.count() == 1
    assert panel.findChildren(QComboBox) == [panel.segmentation_combo]
    assert not panel.findChildren(QSlider) and not panel.findChildren(QDoubleSpinBox)
    assert viewer.controller.three_d_scene().image_values is not None
    assert 'adjustments are in the 3D window' in panel.notice.text()
    calls = []
    monkeypatch.setattr(panel.process, 'start', lambda scene=None: calls.append(scene))
    monkeypatch.setattr(panel.process, 'poll', lambda: ProcessStatus())
    panel.test_button.click()
    assert calls == [None]


def test_editing_scene_mask_closes_only_the_obsolete_snapshot(app, viewer, tmp_path, monkeypatch):
    scan, choices = prepare_masks(viewer, tmp_path)
    c = viewer.controller
    c.commit_import(c.prepare_import(scan, choices, replace_workspace=True))
    service, panel = c.segmentation, viewer.three_d_controls
    mask, = service.maps()
    source = mask.labels[0]
    target = service.create_segment(mask.target_dataset_id, mask.values.shape, mask.affine,
                                    'Reviewed', map_id=mask.segmentation_id)
    _, label = service.label(target)
    service.select((mask.segmentation_id, source.value))
    opened = []
    monkeypatch.setattr(panel.process, 'start', opened.append)
    monkeypatch.setattr(panel.process, 'poll', lambda: ProcessStatus(running=bool(opened)))
    monkeypatch.setattr(panel.process, 'stop', opened.clear)
    panel._open()
    reviewed = service.calculate_elements()
    service.set_highlight(reviewed, (reviewed.elements[0].value,))
    panel.refresh()
    assert opened
    service.change_elements(reviewed, (reviewed.elements[0].value,),
                            destination=(mask.segmentation_id, label.label_id))
    panel.refresh()
    assert not opened and panel.open_button.isEnabled()
    assert "updated segmentation" in panel.status_label.text()
    panel._open()
    assert opened[0].mask_values is service.get(mask.segmentation_id).values
