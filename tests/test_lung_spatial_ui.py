"""Exact committed CT Fusion endpoints opt into shared physical point/plane tools."""
import pytest
from test_import_ui import app, viewer
from test_lung_workspace import pair, recipe, lung
from test_lung_masking_ui import scene, mask_button
from piriview.ui.mask_volume import MaskVolumeDialog

@pytest.mark.parametrize('source',[0,1,2])
@pytest.mark.parametrize('masked',[False,True])
def test_three_way_crosshair_and_locator(viewer,tmp_path,monkeypatch,source,masked):
    if masked:
        scene(viewer,tmp_path,monkeypatch)
        def execute(dialog):
            dialog.select_all(True);dialog.create_volume()
            assert dialog.result_id
            return 0
        monkeypatch.setattr(MaskVolumeDialog,'exec',execute)
        mask_button(viewer).click()
    else:
        ids=pair(viewer,tmp_path);fusion=recipe(viewer,ids)
        lung(viewer);viewer.workspace_presentations.load_fusion(fusion.dataset_id)
    c=viewer.controller
    for i,axis in enumerate(('axial','coronal','sagittal')):c.set_orientation(i,axis)
    identity=viewer.navigation.context(source)['dataset_id']
    assert not viewer.navigation.scroll_sync().enabled
    assert c.navigate_to_patient_point(source,identity,(4.,4.,4.))
    for i in range(3):
        frame=c.viewport_frame(i)
        assert c.viewport_overlay(i).crosshair is not None
        if i!=source:assert c.viewport_overlay(i).locator is not None
    assert not viewer.navigation.scroll_sync().enabled


def test_uncommitted_ct_pair_remains_ineligible(viewer,tmp_path):
    ids=pair(viewer,tmp_path)
    assert viewer.imaging.spatial_pair_basis(*ids) is None
    recipe(viewer,ids)
    assert viewer.imaging.spatial_pair_basis(*ids) is not None
