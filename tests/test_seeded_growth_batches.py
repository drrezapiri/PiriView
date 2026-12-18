"""Real batch boundaries and the reported 28 mL/65536-voxel regression."""
from dataclasses import replace
import math
import numpy as np
import pytest
from piriview.segmentation.effects import calculate_effect, eligible_at, LockField
from piriview.imaging.file_loader import load_file
from test_volume_seeded_effects import request
from test_file_import import controller, open_images, write_nifti
from test_project import save, reload_into


@pytest.mark.parametrize("kind", ["seeded", "seeded3d"])
@pytest.mark.parametrize("erase", [False, True])
def test_growth_transfers_every_batch_and_final_partial_batch(kind, erase):
    shape = (1, 512, 512) if kind == "seeded" else (40, 64, 64)
    old = np.full(shape, int(erase), np.int64)
    req = request(np.ones(shape), values=old, kind=kind, erase=erase,
                  plane=(0, 0), seed=(256, 256) if kind == "seeded" else (20, 32, 32),
                  connectivity=4 if kind == "seeded" else 6)
    for count in (65535, 65536, 65537, 131089):
        result = calculate_effect(replace(req, max_area_cm2=count/100, max_volume_ml=count/1000))
        assert result.selected_count == len(result.indices) == count
        assert np.count_nonzero(result.values != old) == count
        assert np.all(np.diff(result.indices) > 0)
        assert result.physical_size == pytest.approx(count/(100 if kind == "seeded" else 1000))
        assert not result.values.flags.writeable and not result.indices.flags.writeable
        assert np.all(old == int(erase))


def test_reported_voxel_scale_repeated_growth_history_elements_and_exports(tmp_path):
    from piriview.segmentation.training_export import export_training_pair
    c = controller()
    # 65536 voxels on this native grid are exactly 28 mL, as in the report.
    affine = np.diag([-.625, -.625, 1.09375, 1.])
    path = write_nifti(tmp_path/'image.nii', np.ones((64,64,64), np.int16), affine)
    prepared = open_images(c, [path]); c.assign_series_to_cell(prepared.descriptors[0].dataset_id, cell_id=0)
    c.select_cell(0); c.set_slice(0, 32); c.segment_tools.new(0, 'Lung')
    s = c.segmentation
    history = len(s._undo)
    states = []
    voxel_ml = abs(float(np.linalg.det(s.label()[0].affine[:3,:3])))/1000
    assert voxel_ml*65536 == pytest.approx(28)
    total = 0
    for cap in (40., 60.):
        job = c.segment_tools.prepare_effect(0, (1,1), kind='seeded3d', scope='volume',
                connectivity=6, point=(32.,32.), max_volume_ml=cap)
        result = calculate_effect(job.request)
        count = math.floor(cap/voxel_ml)
        assert len(result.indices) == count > 65536
        assert result.physical_size <= cap
        c.segment_tools.accept_effect(job, result); c.segment_tools.apply_effect(0)
        total += count
        assert np.count_nonzero(s.label()[0].values) == total
        states.append(s.label()[0].values.copy())
    assert len(s._undo) == history+2
    elements = s.calculate_elements().elements
    assert len(elements) == 1 and elements[0].voxels == total
    assert elements[0].volume_ml == pytest.approx(total*voxel_ml)
    c.set_slice(0, 33)
    s.history(); np.testing.assert_array_equal(s.label()[0].values, states[0])
    s.history(True); np.testing.assert_array_equal(s.label()[0].values, states[1])
    c.segment_tools.export(s.selected, tmp_path/'result.nrrd')
    np.testing.assert_array_equal(load_file(tmp_path/'result.nrrd')[0].pixels, states[1])
    for binary in (False, True):
        case = 'binary' if binary else 'multiclass'
        target = export_training_pair(c.segment_tools.prepare_training_pair(0, s.selected, binary=binary), tmp_path, case)
        np.testing.assert_array_equal(load_file(target/f'{case}_seg.nii.gz')[0].pixels, states[1] != 0 if binary else states[1])
    save(c, tmp_path/'grow.piriview'); reload_into(c, tmp_path/'grow.piriview')
    np.testing.assert_array_equal(s.label()[0].values, states[1])


@pytest.mark.parametrize("kind,connectivity", [("seeded",4),("seeded",8),("seeded3d",6),("seeded3d",26)])
def test_flat_frontier_cannot_wrap_across_native_edges(kind, connectivity):
    image = np.zeros((4,5,6)); image[:,0,0] = image[:,-1,-1] = 1
    req = request(image, kind=kind, plane=(0,0), seed=(0,0) if kind == 'seeded' else (0,0,0), connectivity=connectivity)
    result = calculate_effect(req)
    assert result.selected_count == (1 if kind == 'seeded' else 4)
    assert not result.values[:,-1,-1].any()


@pytest.mark.parametrize("orientation,axis", [('axial',0),('coronal',1),('sagittal',2)])
def test_optimized_2d_frontier_changes_only_original_plane(orientation, axis):
    shape = (5,6,7)
    req = request(np.ones(shape), kind='seeded', plane=(axis,1), seed=(0,0), connectivity=8)
    result = calculate_effect(req)
    expected = np.zeros(shape, np.int64)
    slices = [slice(None)]*3; slices[axis] = 1; expected[tuple(slices)] = 1
    np.testing.assert_array_equal(result.values, expected)


@pytest.mark.parametrize("axis", [0,1,2])
@pytest.mark.parametrize("erase", [False,True])
def test_same_grid_qualification_matches_mapped_sampling_on_strided_data(axis, erase):
    image = np.arange(7*8*9, dtype=float).reshape(7,8,9).transpose(2,1,0)
    image[0,0,:3] = (np.nan, np.inf, -np.inf)
    values = (image > 100).astype(np.int64)
    lock = np.zeros_like(image, dtype=np.int64); lock[:,2,:] = 9
    req = request(image, values=values, erase=erase, threshold=(50,400),
                  image_range=(axis,1,4), locks=(LockField(lock,np.eye(4),(9,)),))
    # Tiny offset uses the general mapping path but selects identical source
    # voxel centers; it is an independent reference for the same-grid fast path.
    shifted = np.eye(4); shifted[:3,3] = 1e-10
    mapped = replace(req, mask_to_image=shifted, locks=(LockField(lock,shifted,(9,)),))
    indices = np.arange(image.size, dtype=np.int64)[::-1]
    np.testing.assert_array_equal(eligible_at(req,indices), eligible_at(mapped,indices))
