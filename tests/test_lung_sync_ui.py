"""Lung uses the same toolbar, membership and physical Nav2 matching as Viewer."""
import pytest
from piriview.core.workspace import CollageLayout
from test_import_ui import app, viewer
from test_lung_workspace import pair, recipe, lung
from test_viewer_workspaces import choose
from test_scroll_sync_ui import wheel


def loaded(viewer, tmp_path):
    ids = pair(viewer, tmp_path)
    result = recipe(viewer, ids)
    lung(viewer)
    viewer.workspace_presentations.load_fusion(result.dataset_id)
    for cell in range(3):
        viewer.controller.set_slice(cell, 0)
    return result


def enable(viewer):
    controls = viewer.scroll_sync_controls
    for cell in range(3):
        controls.member_boxes[cell].click()
    controls.toggle.click()
    assert viewer.navigation.scroll_sync().enabled
    assert viewer.navigation.scroll_sync().cell_ids == (0, 1, 2)


def indices(viewer):
    return tuple(viewer.navigation.state(i).slice_index for i in range(3))


@pytest.mark.parametrize('source,steps,expected', [(0, 4, (4,4,2)), (1, 6, (6,6,3)), (2, 3, (6,6,3))])
def test_real_toolbar_and_wheel_maps_each_direction(viewer, app, tmp_path, source, steps, expected):
    loaded(viewer, tmp_path)
    enable(viewer)
    viewer.controller.apply_ct_window_preset(1, 'Lung')
    viewer.controller.change_view(2, 'zoom', steps=2)
    displays = [(viewer.controller.window_level_for_cell(i), viewer.navigation.view_transform(i)) for i in range(3)]
    events = []
    viewer.controller.subscribe(events.append)
    wheel(viewer.viewports[source], steps); app.processEvents()
    assert indices(viewer) == expected
    assert not events[-1].payload['sync_skipped']
    assert displays == [(viewer.controller.window_level_for_cell(i), viewer.navigation.view_transform(i)) for i in range(3)]
    assert all(viewer.viewports[i].image_label.pixmap() for i in range(3))


def test_off_membership_hidden_and_orientation_safeguards(viewer, app, tmp_path):
    loaded(viewer, tmp_path)
    for i in range(3):viewer.scroll_sync_controls.member_boxes[i].click()
    wheel(viewer.viewports[0], 2)
    assert indices(viewer) == (2,0,0)
    viewer.scroll_sync_controls.toggle.click()
    viewer.controller.set_slice(0, 4)
    assert indices(viewer) == (4,4,2)
    viewer.scroll_sync_controls.member_boxes[2].click()
    viewer.controller.set_slice(0, 6)
    assert indices(viewer) == (6,6,2)
    viewer.scroll_sync_controls.member_boxes[2].click()
    viewer.controller.set_orientation(2, 'coronal')
    before=viewer.navigation.state(2).slice_index
    events=[];viewer.controller.subscribe(events.append)
    viewer.controller.set_slice(0, 2)
    assert viewer.navigation.state(2).slice_index == before
    assert events[-1].payload['sync_skipped']
    assert any(link.target is None for link in viewer.controller.scroll_sync_links(0))
    viewer.controller.set_orientation(2, 'axial')
    viewer.layout_buttons.setCurrentIndex(viewer.layout_buttons.findData(CollageLayout.PAIR))
    hidden=viewer.navigation.state(2).snapshot()
    viewer.controller.set_slice(0, 4)
    assert viewer.navigation.state(2).snapshot() == hidden
    viewer.scroll_sync_controls.toggle.click()
    viewer.controller.set_slice(1, 1)
    assert viewer.navigation.state(0).slice_index == 4


def test_workspace_sync_states_are_independent_and_survive_return(viewer, tmp_path):
    ids = pair(viewer, tmp_path)
    for i in (0,1):viewer.controller.set_scroll_sync_member(i, True)
    viewer.controller.set_scroll_sync_enabled(True)
    standard = viewer.navigation.workspace_snapshot()
    result = recipe(viewer, ids)
    lung(viewer)
    viewer.workspace_presentations.load_fusion(result.dataset_id)
    assert not viewer.navigation.scroll_sync().enabled
    assert viewer.navigation.scroll_sync().cell_ids == ()
    enable(viewer)
    viewer.scroll_sync_controls.member_boxes[1].click()
    lung_state = viewer.navigation.workspace_snapshot()
    choose(viewer, 'standard')
    assert viewer.navigation.workspace_snapshot() == standard
    assert viewer.scroll_sync_controls.toggle.isChecked()
    assert [b.isChecked() for b in viewer.scroll_sync_controls.member_boxes] == [True,True,False,False]
    choose(viewer, 'vascular')
    assert viewer.navigation.workspace_snapshot() == standard
    choose(viewer, 'lung')
    assert viewer.navigation.workspace_snapshot() == lung_state
    assert [b.isChecked() for b in viewer.scroll_sync_controls.member_boxes] == [True,False,True,False]


@pytest.mark.parametrize('options,word',[
    ({'origin':(0,0,20)},'coverage'),
    ({'orientation':(0,1,0,0,0,1)},'parallel'),
])
def test_nonparallel_or_outside_coverage_keeps_peer_with_diagnostic(viewer,tmp_path,options,word):
    from sync_fixtures import write_sync_pair
    ids=write_sync_pair(tmp_path,pet_options={'modality':'CT',**options})
    viewer.controller.open_dicom_folder(tmp_path)
    result=recipe(viewer,ids)
    lung(viewer);viewer.workspace_presentations.load_fusion(result.dataset_id)
    enable(viewer)
    before=viewer.navigation.state(2).slice_index
    events=[];viewer.controller.subscribe(events.append)
    viewer.controller.set_slice(0,0)
    assert viewer.navigation.state(1).slice_index==0
    assert viewer.navigation.state(2).slice_index==before
    skipped=dict(events[-1].payload['sync_skipped'])
    assert 2 in skipped and word in skipped[2].lower()
    assert viewer.scroll_sync_controls.member_boxes[2].toolTip()


@pytest.mark.parametrize('missing',['geometry','frame'])
def test_unavailable_geometry_or_frame_never_invents_a_mapping(viewer,tmp_path,monkeypatch,missing):
    from dataclasses import replace
    result=loaded(viewer,tmp_path)
    enable(viewer)
    overlay=viewer.imaging.loaded_dataset(result.overlay_dataset_id)
    geometry=None if missing=='geometry' else replace(overlay.mpr_geometry,frame_of_reference_uid='')
    before=viewer.navigation.workspace_snapshot()
    with monkeypatch.context() as scoped:
        scoped.setattr(overlay,'mpr_geometry',geometry)
        links=viewer.controller.scroll_sync_links(1)
        peer=next(link for link in links if link.cell_id==2)
        assert peer.target is None and peer.description
    assert viewer.navigation.workspace_snapshot()==before


def test_existing_sync_popup_is_usable_in_lung(viewer,app,tmp_path):
    import os
    from pathlib import Path
    loaded(viewer,tmp_path)
    viewer.viewer_toolbar.open_panel('sync');app.processEvents()
    controls=viewer.scroll_sync_controls
    assert controls.isVisible()
    assert all(controls.member_boxes[i].isVisible() and controls.member_boxes[i].isEnabled() for i in range(3))
    enable(viewer);app.processEvents()
    assert '3 views linked' in controls.help_label.text().lower()
    if os.environ.get('LUNG_SCREENSHOT_DIR'):
        root=Path(os.environ['LUNG_SCREENSHOT_DIR']);root.mkdir(exist_ok=True)
        viewer.grab().save(str(root/f'lung02-sync-{os.environ.get("QT_SCALE_FACTOR","1")}.png'))
