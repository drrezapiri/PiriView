from dataclasses import replace
from threading import Event
import json
import numpy as np
import pytest

from piriview.imaging.masked_volume import capture, prepare, staged_workspace, publish, affine, export_result
from piriview.segmentation.models import LabelMap, SegmentLabel
from test_file_import import controller, open_images, write_nifti


def scene(tmp_path):
    c = controller()
    data = np.arange(120, dtype=np.float32).reshape(4, 5, 6)
    data[1, 1, 1] = 0
    descriptor = open_images(c, [write_nifti(tmp_path/'source.nii', data)]).descriptors[0]
    source = c.imaging.loaded_dataset(descriptor.dataset_id)
    values = np.zeros(source.shape, np.uint8)
    values[1:4, 1:4, 1:3] = 1
    values[2, 2, 2] = 0
    values[4, 3, 2] = 2
    mask = LabelMap('seg:mask', '', 'Lungs', values, affine(source), source.dataset_id,
                    (SegmentLabel(1, 'Left', (255, 0, 0)), SegmentLabel(2, 'Right', (0, 255, 0))), 'Reviewed synthetic association')
    c.segmentation.commit((mask,), replace_workspace=False)
    return c, source, mask


@pytest.mark.parametrize('crop', [True, False])
@pytest.mark.parametrize('include_names', [False, True])
def test_mask_snapshot_export_and_restore(tmp_path, crop, include_names):
    c, source, mask = scene(tmp_path)
    request = capture(c.imaging, c.segmentation, source.dataset_id, mask.segmentation_id, (1, 2), 'Lungs', crop)
    folder = prepare(request, tmp_path/'derived', Event())
    staged = staged_workspace(request, folder)
    derived = staged.imaging.loaded_dataset(staged.imaging.series()[-1].dataset_id)
    keep = np.isin(mask.values, (1, 2))
    expected = np.where(keep, source.volume, np.nan)
    if crop:
        expected = expected[1:5, 1:4, 1:3]
        np.testing.assert_allclose(affine(derived)[:3, 3], (affine(source) @ [1, 1, 1, 1])[:3])
    np.testing.assert_array_equal(derived.volume, expected)
    assert derived.value_semantics == source.value_semantics
    publish(c.imaging, c.segmentation, request, staged)
    assert c.imaging.loaded_dataset(source.dataset_id) is source
    export_result(folder, tmp_path/'export', Event())
    from piriview.imaging.file_loader import load_file, image_dataset
    reloaded = image_dataset(load_file(tmp_path/'export/layer_0.nii.gz')[0])
    np.testing.assert_array_equal(reloaded.volume, expected)
    assert reloaded.masked_metadata['segmentation_id'] == mask.segmentation_id
    # Existing project source-reference persistence, including a fresh controller.
    from test_project import save, reload_into
    save(c, tmp_path/'masked.piriview')
    fresh = controller()
    reload_into(fresh, tmp_path/'masked.piriview')
    restored = fresh.imaging.loaded_dataset(derived.dataset_id)
    np.testing.assert_array_equal(restored.volume, expected)
    assert restored.value_semantics == source.value_semantics
    assert restored.masked_metadata == derived.masked_metadata
    assert np.array_equal(source.volume, request.sources[0].volume)
    from piriview.project.exporting import export_project_files
    import nibabel as nib
    from piriview.core.workspace import WorkspacePresentation
    target = export_project_files(c.capture_project(WorkspacePresentation()), tmp_path/'case-export', include_names=include_names)
    manifest = json.loads((target/'case_001/case_manifest.json').read_text())
    entry = next(i for i in manifest['images'] if i['dataset_id'] == derived.dataset_id)
    np.testing.assert_array_equal(np.asarray(nib.load(target/'case_001'/entry['file']).dataobj).transpose(2,1,0), expected)
    assert entry['masked_volume']['segmentation_id'] == mask.segmentation_id
    assert entry['value_semantics']['unit_code'] == derived.value_semantics.unit_code
    assert entry['masked_volume']['description'] == ('Lungs' if include_names else entry['name'])
    assert [l['name'] for l in entry['masked_volume']['labels']] == (
        ['Left', 'Right'] if include_names else ['Segment 1', 'Segment 2'])
    assert [l['name'] for l in entry['masked_volume']['copied_segmentation']['labels']] == (
        ['Left', 'Right'] if include_names else ['Segment 1', 'Segment 2'])
    assert [l['name'] for l in derived.masked_metadata['labels']] == ['Left', 'Right']


@pytest.mark.parametrize('changed', ['segmentation', 'catalog', 'alignment'])
def test_cancel_empty_and_stale_do_not_publish(tmp_path, changed):
    c, source, mask = scene(tmp_path)
    with pytest.raises(ValueError):
        capture(c.imaging, c.segmentation, source.dataset_id, mask.segmentation_id, (), 'Empty')
    request = capture(c.imaging, c.segmentation, source.dataset_id, mask.segmentation_id, (1,), 'Lungs')
    cancel = Event(); cancel.set()
    with pytest.raises(Exception, match='cancelled'):
        prepare(request, tmp_path/'cancelled', cancel)
    assert not (tmp_path/'cancelled').exists()
    folder = prepare(request, tmp_path/'ready', Event())
    staged = staged_workspace(request, folder)
    if changed == 'segmentation':
        c.segmentation.commit((), replace_workspace=False)
    elif changed == 'catalog':
        c.imaging._catalog_revision += 1
    else:
        c.imaging._alignment_revision += 1
    before = c.imaging.series()
    with pytest.raises(ValueError, match='changed'):
        publish(c.imaging, c.segmentation, request, staged)
    assert c.imaging.series() == before


@pytest.mark.parametrize('translation', [0., 5.])
def test_fusion_both_native_grids_and_atomic_reload(tmp_path, translation):
    from piriview.imaging.workspace import ImagingWorkspace
    from piriview.imaging.service import ImagingService
    from piriview.imaging.relationships import CoordinateLink
    from piriview.imaging.transforms import RigidTransform
    from piriview.fusion.workspace import FusionWorkspace
    from test_project import save, reload_into
    c, base, mask = scene(tmp_path)
    original = c.imaging.series()[0]
    # Separate grid with half-sized native steps, physically covering the base.
    base_a = affine(base)
    overlay_a = base_a.copy(); overlay_a[:3, :3] *= .5
    overlay_a[0, 3] += translation
    overlay_data = np.ones(tuple(2*n for n in base.shape), np.float32) * 7
    ras = np.diag([-1., -1., 1., 1.]) @ overlay_a
    d = open_images(c, [write_nifti(tmp_path/'iodine.nii', overlay_data.transpose(2,1,0), ras)]).descriptors[0]
    overlay = c.imaging.loaded_dataset(d.dataset_id)
    descriptors = (replace(original, modality='CT'), d)
    base.modality = 'CT'
    link = CoordinateLink(base.dataset_id, overlay.dataset_id, base.mpr_geometry.frame_of_reference_uid,
                          overlay.mpr_geometry.frame_of_reference_uid, RigidTransform(translation=(translation,0.,0.)))
    c.imaging.adopt_workspace(ImagingService.from_workspace(ImagingWorkspace(descriptors, (base, overlay), (link,))))
    fusion = FusionWorkspace(c.imaging)
    fusion.select_sources(base.dataset_id, overlay.dataset_id)
    recipe = fusion.commit(description='CT iodine', confirmed=True)
    request = capture(c.imaging, c.segmentation, recipe.dataset_id, mask.segmentation_id, (1,2), 'Lung fusion')
    folder = prepare(request, tmp_path/'fusion-derived', Event())
    staged = staged_workspace(request, folder)
    new_recipe = staged.imaging.series()[-1]
    new_base = staged.imaging.loaded_dataset(new_recipe.base_dataset_id)
    new_overlay = staged.imaging.loaded_dataset(new_recipe.overlay_dataset_id)
    assert new_base.shape != new_overlay.shape
    assert np.all(new_overlay.volume[np.isfinite(new_overlay.volume)] == 7)
    assert np.isnan(new_base.volume).any() and np.isnan(new_overlay.volume).any()
    np.testing.assert_allclose(affine(new_overlay)[:3,:3], overlay_a[:3,:3])
    # Check every retained overlay sample against the original native-grid value
    # and mask's reviewed rigid mapping, without a regridded intermediate.
    zz, yy, xx = np.indices(new_overlay.shape)
    patient = np.column_stack((xx.ravel(), yy.ravel(), zz.ravel())) @ affine(new_overlay)[:3,:3].T + affine(new_overlay)[:3,3]
    original_mask_points = RigidTransform(translation=(-translation,0.,0.)).points(patient)
    index = np.floor(original_mask_points @ np.linalg.inv(mask.affine)[:3,:3].T + np.linalg.inv(mask.affine)[:3,3] + .5).astype(int)
    inside = np.all((index >= 0) & (index < np.array(mask.values.shape[::-1])), axis=1)
    expected = np.zeros(len(index),bool)
    expected[inside] = np.isin(mask.values[tuple(index[inside,::-1].T)],(1,2))
    np.testing.assert_array_equal(np.isfinite(new_overlay.volume).ravel(),expected)
    np.testing.assert_allclose(staged.imaging.coordinate_transform(new_overlay.dataset_id, new_base.dataset_id).translation,
                              (-translation,0.,0.))
    publish(c.imaging, c.segmentation, request, staged)
    save(c, tmp_path/'fusion.piriview')
    fresh = controller(); reload_into(fresh, tmp_path/'fusion.piriview')
    assert fresh.imaging.fusion_descriptor(new_recipe.dataset_id) == new_recipe
    np.testing.assert_array_equal(fresh.imaging.loaded_dataset(new_overlay.dataset_id).volume, new_overlay.volume)


def test_validity_locks_and_real_zero(tmp_path):
    from piriview.segmentation.effects import LockField, locked_at
    from piriview.rendering.grayscale import render_grayscale_slice
    c, source, mask = scene(tmp_path)
    request = capture(c.imaging,c.segmentation,source.dataset_id,mask.segmentation_id,(1,),'Lungs',False)
    folder = prepare(request,tmp_path/'snapshot',Event())
    staged = staged_workspace(request,folder)
    result=staged.imaging.loaded_dataset(staged.imaging.series()[-1].dataset_id)
    assert result.volume[1,1,1] == 0 and np.isfinite(result.volume[1,1,1])
    assert np.isnan(result.volume[0,0,0])
    field=LockField(result.volume,np.eye(4),None)
    assert locked_at(np.array([[0,0,0],[1,1,1],[-1,0,0]]),(field,)).tolist()==[True,False,True]
    assert render_grayscale_slice(result.volume[0],invert=True).max()==0
    from piriview.quantification.models import Grid, VolumeInputs, VolumeSpec, MetricRequest
    from piriview.quantification import calculate
    grid=Grid(result.shape,tuple(float(x) for x in affine(result).flat))
    stats=calculate(VolumeSpec('region',1,'source',metrics=tuple(MetricRequest(k) for k in
        ('mean','finite_count','excluded_count'))),VolumeInputs(np.ones(result.shape,np.uint8),grid,result.volume,grid,'source'))
    assert stats.metric('finite_count').value==np.isfinite(result.volume).sum()
    assert stats.metric('excluded_count').value==np.isnan(result.volume).sum()
    assert stats.metric('mean').value==pytest.approx(np.nanmean(result.volume))


@pytest.mark.parametrize('angle',[0,.37])
def test_oblique_anisotropic_crop_physical_landmarks(tmp_path,angle):
    from piriview.imaging.masked_volume import masked_layer
    from piriview.imaging.transforms import RigidTransform
    from piriview.imaging.file_loader import load_file,image_dataset
    a=np.diag([.7,1.3,2.5,1.]);a[:3,3]=(18,-21,30)
    r=np.array([[np.cos(angle),-np.sin(angle),0],[np.sin(angle),np.cos(angle),0],[0,0,1.]])
    a[:3,:3]=r@a[:3,:3]
    source=image_dataset(load_file(write_nifti(tmp_path/'oblique.nii',np.arange(210,dtype=np.float32).reshape(5,6,7),a))[0])
    values=np.zeros(source.shape,np.uint8);values[1:4,2:5,1:3]=1
    mask=LabelMap('seg:oblique','','Mask',values,affine(source),source.dataset_id,(SegmentLabel(1,'Region',(1,2,3)),),'reviewed')
    out,new_a=masked_layer(source,mask,(1,),RigidTransform(),True,Event())
    np.testing.assert_array_equal(out,source.volume[1:4,2:5,1:3])
    for index in np.ndindex(out.shape):
        np.testing.assert_allclose((new_a@[*index[::-1],1])[:3],(affine(source)@[*((np.array(index)+[1,2,1])[::-1]),1])[:3],atol=1e-10)


def test_further_segmentation_and_statistics_ignore_excluded_background(tmp_path):
    from test_segment_editing import stroke
    from piriview.segmentation.postprocessing import calculate_postprocess
    from piriview.quantification.runs import BindingRequest
    from piriview.quantification.models import VolumeSpec, MetricRequest
    from test_statistics_service import drain
    c, source, mask = scene(tmp_path)
    request = capture(c.imaging, c.segmentation, source.dataset_id, mask.segmentation_id, (1,), 'Lungs', False)
    staged = staged_workspace(request, prepare(request, tmp_path/'derived', Event()))
    derived = staged.imaging.series()[-1].dataset_id
    publish(c.imaging, c.segmentation, request, staged)
    c.assign_series_to_cell(derived, cell_id=0); c.select_cell(0)
    c.set_orientation(0, 'axial'); c.set_slice(0, 1)
    identity = c.segment_tools.new(0, 'Abnormality')
    stroke(c, [(0., 0.), (1., 1.)], radius=.51)
    values = c.segmentation.get(identity[0]).values
    assert values[1,0,0] == 0 and values[1,1,1] == identity[1]
    # Native morphology cannot grow into excluded samples.
    job = c.segment_tools.prepare_postprocess(0, operation='dilate', scope='volume', radius_mm=3.)
    c.segment_tools.accept_effect(job, calculate_postprocess(job.request))
    c.segment_tools.apply_effect(0)
    values = c.segmentation.get(identity[0]).values
    numerical = c.imaging.loaded_dataset(derived).volume
    assert not values[~np.isfinite(numerical)].any()
    assert values.any()
    # The shared physical-plane adapter must preserve invalid/out-of-grid locks,
    # rather than turn an unavailable scalar sample into a finite zero.
    from types import SimpleNamespace
    a = affine(c.imaging.loaded_dataset(derived))
    points = np.array([[[1.,1.,1.],[-1.,1.,1.]]]) @ a[:3,:3].T + a[:3,3]
    footprint = SimpleNamespace(points=lambda:points, origin=tuple(points[0,0]),
        row_step=tuple(a[:3,1]),column_step=tuple(a[:3,0]))
    _, fields, _ = c.segment_tools.plane_raster(SimpleNamespace(footprint=footprint,shape=(1,2)),
        c.segmentation.get(identity[0]))
    assert np.isfinite(fields[-1].values[0,0,0]) and np.isnan(fields[-1].values[0,0,1])
    run = c.statistics.submit((BindingRequest(VolumeSpec('derived', identity[1], 's',
        metrics=(MetricRequest('mean'), MetricRequest('finite_count'))), identity[0], derived),), c.current_user)
    drain(c.statistics)
    assert c.statistics.status(run).state == 'succeeded'
    result = c.statistics.result(run)
    assert next(m for m in result.metrics if m.metric_id=='mean').value == pytest.approx(np.mean(numerical[values != 0]))
    c.statistics.close()
    # Later source edits cannot alter either snapshot's numerical bytes.
    snapshot = numerical.copy()
    c.segmentation.select((mask.segmentation_id, 1))
    c.segmentation.delete_segment((mask.segmentation_id, 1))
    np.testing.assert_array_equal(numerical, snapshot)
    assert c.imaging.loaded_dataset(source.dataset_id) is source


def test_midway_cancel_and_numerical_failure_leave_no_output(tmp_path):
    from piriview.imaging.masked_volume import masked_layer
    from piriview.imaging.transforms import RigidTransform
    from piriview.core.cancellation import ComputationCancelled
    c, source, mask = scene(tmp_path)
    request = capture(c.imaging, c.segmentation, source.dataset_id, mask.segmentation_id, (1,), 'Lungs')
    cancel = Event()
    with pytest.raises(ComputationCancelled):
        prepare(request, tmp_path/'cancel', cancel, lambda *args: cancel.set())
    assert not (tmp_path/'cancel').exists()
    empty = replace(mask, values=np.zeros(mask.values.shape, np.uint8))
    with pytest.raises(ValueError, match='no valid samples'):
        prepare(replace(request, mask=empty), tmp_path/'empty', Event())
    assert not (tmp_path/'empty').exists()
    raw = source.volume
    source.volume = np.full(raw.shape, 2**54, np.uint64)
    with pytest.raises(ValueError, match='exact float64'):
        masked_layer(source, mask, (1,), RigidTransform(), False, Event())
    source.volume = raw


@pytest.mark.parametrize('kind', ['ct_hu', 'pet_suvbw'])
def test_original_quantitative_calibration_is_carried_without_rescaling(tmp_path, kind):
    from piriview.imaging.calibration import QuantitativeCalibration
    from piriview.imaging.pet import PetValueUnits
    c, source, mask = scene(tmp_path)
    source.modality = 'CT' if kind == 'ct_hu' else 'PT'
    calibration = (QuantitativeCalibration(kind, 'Synthetic original evidence', 'Test reviewer')
        if kind == 'ct_hu' else QuantitativeCalibration(kind, 'Synthetic original evidence', 'Test reviewer',
            'BQML', 70., 100_000_000., 6000.))
    source.quantitative_calibration = calibration
    source.value_semantics = calibration.semantics
    if kind == 'pet_suvbw':
        source.pet_units = PetValueUnits('BQML')
    request = capture(c.imaging,c.segmentation,source.dataset_id,mask.segmentation_id,(1,), 'Calibrated',False)
    staged = staged_workspace(request,prepare(request,tmp_path/'calibrated',Event()))
    result = staged.imaging.loaded_dataset(staged.imaging.series()[-1].dataset_id)
    assert result.quantitative_calibration == calibration
    assert result.value_semantics == source.value_semantics
    assert result.pet_units == source.pet_units
    np.testing.assert_array_equal(result.volume[np.isfinite(result.volume)],source.volume[mask.values==1])
