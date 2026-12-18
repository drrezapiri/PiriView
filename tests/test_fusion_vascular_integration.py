"""Fusion alignment and source-bound VASC geometry coexist in one saved project."""

import numpy as np
import pytest

from piriview.fusion.workspace import FusionWorkspace
from piriview.vascular.models import PathSource
from piriview.vascular.reconstruction import ReconstructionRequest, Reconstructor
from piriview.vascular.views import VesselView
from test_fusion_ct import ct_pair as ct_pair
from test_project import reload_into, save


@pytest.mark.parametrize('kind', ['straightened', 'stretched', 'projected'])
def test_ct_fusion_creation_edit_and_project_restore_preserve_vascular_geometry(ct_pair, tmp_path, kind):
    c, ids, fusion = ct_pair
    dataset = c.imaging.loaded_dataset(ids[0])
    original_pixels = dataset.volume.copy()
    original_geometry = dataset.mpr_geometry
    c.vascular.new(PathSource.from_dataset(dataset))
    for p in ((2, 4, 3), (4, 4, 5), (6, 4, 4)):
        c.vascular.add(dataset.mpr_geometry.patient_point(*p))
    c.vascular.finish(c.current_user)
    path = c.vascular.get()
    view = VesselView(0, kind, path.path_id, ids[0], fov_mm=4.)
    c.vascular.put_view(view)
    orthogonal = c.vascular.new_orthogonal(position_mm=2.)
    c.vascular.assign_view(orthogonal.for_cell(1))
    annotations = c.vascular.annotations

    def reconstruct():
        saved_path = c.vascular.get(path.path_id)
        return Reconstructor().calculate(ReconstructionRequest(
            annotations.case_id, c.vascular.view(0), saved_path,
            c.imaging.loaded_dataset(ids[0]))).reslice.values

    original_cpr = reconstruct()
    fusion.adjust_alignment((.5, 0, 0), (0, 0, 12))
    preview = fusion.preview(0).overlay
    recipe = fusion.commit(description='CT Fusion with VASC', confirmed=True)
    c.assign_series_to_cell(recipe.dataset_id, cell_id=2)
    c.select_cell(2)
    c.set_slice(2, 4)
    assert c.vascular.annotations == annotations
    np.testing.assert_array_equal(reconstruct(), original_cpr)
    np.testing.assert_allclose(c.viewport_frame(2).overlay_pixels, preview, equal_nan=True)

    project = tmp_path / 'vascular-with-ct-fusion.piriview'
    save(c, project)
    reload_into(c, project)
    assert c.vascular.annotations == annotations
    assert c.imaging.coordinate_transform(ids[1], ids[0]) == fusion.mapping
    np.testing.assert_array_equal(reconstruct(), original_cpr)
    np.testing.assert_allclose(c.viewport_frame(2).overlay_pixels, preview, equal_nan=True)

    edit = FusionWorkspace(c.imaging)
    edit.select_sources(*ids, c.imaging.fusion_descriptor(recipe.dataset_id))
    edit.adjust_alignment((0, .5, 0), (0, 0, 0))
    edited_preview = edit.preview(0).overlay
    edit.commit(description='Ignored', confirmed=True, existing_id=recipe.dataset_id)
    np.testing.assert_allclose(c.viewport_frame(2).overlay_pixels, edited_preview, equal_nan=True)
    assert c.vascular.annotations == annotations
    np.testing.assert_array_equal(reconstruct(), original_cpr)
    np.testing.assert_array_equal(c.imaging.loaded_dataset(ids[0]).volume, original_pixels)
    assert c.imaging.loaded_dataset(ids[0]).mpr_geometry == original_geometry
