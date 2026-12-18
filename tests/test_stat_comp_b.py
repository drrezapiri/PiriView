"""Physical comparison oracles, lifecycle/export and bounded resource semantics."""
from dataclasses import replace
from types import SimpleNamespace
from threading import Event
import csv
import io
import json
from zipfile import ZipFile

import numpy as np
import pytest

from piriview.core.provenance import UserIdentity
from piriview.imaging.coordinate_mapping import image_coordinate_mapping
from piriview.imaging.relationships import CoordinateLink
from piriview.imaging.transforms import RigidTransform
from piriview.quantification.comparison import (CaseComparison, ComparisonPlan, LabelPair,
    calculate_comparison, decode_comparison_result)
from piriview.quantification.comparison_geometry import SURFACE_METRICS, _nearest
from piriview.quantification.models import CalculationCancelled, Limits
from piriview.quantification.registry import resolve
from piriview.segmentation.models import LabelMap, SegmentLabel
from piriview.segmentation.service import SegmentationService
from piriview.batch.statistics import job_path, read_job, read_result
from test_batch import setup_batch
from test_stat_comp_a import _case_with_second_mask
from test_import_ui import app, viewer


USER = UserIdentity('local:comparison-b', 'tester')


def inputs(left, right, ra=None, ca=None, *, anchors=('image:a', 'image:a'), link=None):
    ra = np.eye(4) if ra is None else ra
    ca = ra if ca is None else ca
    labels = lambda values: tuple(SegmentLabel(v, f'Label {v}', (0, 255, 0)) for v in values)
    reference = LabelMap('seg:ref', '', 'Reference', np.asarray(left, dtype=np.uint64), ra,
                         anchors[0], labels((1, 2)), 'Reviewed reference')
    comparison = LabelMap('seg:comp', '', 'Comparison', np.asarray(right, dtype=np.uint64), ca,
                          anchors[1], labels((3, 4)), 'Reviewed reference')
    segmentation = SegmentationService(); segmentation.commit((reference, comparison), replace_workspace=True)
    datasets = {anchor: SimpleNamespace(dataset_id=anchor,
        mpr_geometry=SimpleNamespace(frame_of_reference_uid='frame:'+anchor)) for anchor in anchors}
    imaging = SimpleNamespace(alignment_revision=7, image_coordinate_mapping=lambda source, target:
        image_coordinate_mapping(datasets[source], datasets[target], link))
    prepared = SimpleNamespace(segmentation=segmentation, imaging=imaging)
    case = SimpleNamespace(case_id='a'*32, current=SimpleNamespace(sha256='b'*64))
    selection = CaseComparison(case.case_id, 'seg:ref', 'seg:comp', (LabelPair('Label 1', 1, 'Label 3', 3),))
    return prepared, case, selection


def run(left, right, ra=None, ca=None, tolerance=1, **kwargs):
    result = calculate_comparison(*inputs(left, right, ra, ca, **kwargs), USER,
                                  surface_tolerance_mm=tolerance)
    return result, {m.metric_id: m for m in result.pairs[0].metrics}


def test_identical_and_registered_definitions():
    left = np.zeros((5, 6, 7), np.uint8); left[1:4, 1:5, 1:6] = 1
    result, metrics = run(left, left*3)
    assert [metrics[k].value for k in SURFACE_METRICS] == [0, 0, 1]
    assert metrics['dice'].value == 1
    assert result.geometry.sampling_policy == 'native_exact'
    assert result.geometry.comparison_lattice == 'reference_native'
    assert result.geometry.mapping_id and result.geometry.mapping_version
    assert decode_comparison_result(json.loads(json.dumps(result.to_dict(), allow_nan=False))) == result
    for k in SURFACE_METRICS:
        definition = resolve(k)
        assert definition.method_version == '1'
        assert definition.scopes == ('segmentation_comparison',)
        assert definition.unit_rule == ('1' if k == 'surface_dice' else 'mm')


@pytest.mark.parametrize('rotated', [False, True])
def test_translated_cube_anisotropic_rotated_affine(rotated):
    affine = np.diag([2., 3., 4., 1.])
    if rotated:
        rotation = np.asarray(RigidTransform.from_controls(angles=(23, 41, 57)).rotation).reshape(3, 3)
        affine[:3, :3] = rotation @ affine[:3, :3]
    left = np.zeros((8, 8, 10), np.uint8); left[2:6, 2:6, 1:5] = 1
    right = np.zeros_like(left); right[2:6, 2:6, 3:7] = 3
    _, m = run(left, right, affine, tolerance=4.0000001)
    assert m['hd100_mm'].value == pytest.approx(4)
    assert m['surface_dice'].value == 1


def test_full_sheared_affine_matches_independent_six_face_point_oracle():
    affine = np.array([[2, .4, .3, 10], [0, 3, .8, -20], [.2, 0, 4, 30], [0, 0, 0, 1.]])
    left = np.zeros((3, 3, 5), np.uint8); left[1, 1, 1] = 1
    right = np.zeros_like(left); right[1, 1, 3] = 3
    _, m = run(left, right, affine, tolerance=3.7)
    offsets = np.concatenate((np.eye(3)*.5, -np.eye(3)*.5))
    p = (offsets + [1, 1, 1]) @ affine[:3, :3].T + affine[:3, 3]
    q = (offsets + [3, 1, 1]) @ affine[:3, :3].T + affine[:3, 3]
    matrix = np.linalg.norm(p[:, None] - q[None, :], axis=2)
    distances = np.r_[matrix.min(axis=1), matrix.min(axis=0)]
    areas = np.array([np.linalg.norm(np.cross(affine[:3, a], affine[:3, b]))
                      for a, b in ((1, 2), (0, 2), (0, 1))])
    weights = np.tile(areas, 4)
    assert m['hd100_mm'].value == pytest.approx(distances.max())
    assert m['hd95_mm'].value == pytest.approx(np.quantile(distances, .95, method='linear'))
    assert m['surface_dice'].value == pytest.approx(weights[distances <= 3.7].sum()/weights.sum())


def test_cross_grid_same_physical_cells_and_nearest_discretization():
    ra = np.diag([1., 2., 3., 1.]); ca = np.diag([2., 2., 3., 1.]); ca[0, 3] = .5
    result, m = run([[[1, 1, 0, 0]]], [[[3, 0]]], ra, ca, tolerance=.5)
    assert (m['dice'].value, m['tp_count'].value, m['fp_count'].value, m['fn_count'].value) == (1, 2, 0, 0)
    assert m['hd100_mm'].value == .5  # same cells, different native face-centre samples
    assert m['surface_dice'].value == 1
    assert result.geometry.sampling_policy == 'nearest_cell_v1'
    assert result.reference.grid != result.comparison.grid


def test_explicit_rigid_mapping_direction_and_native_surface_coordinates():
    ra = np.eye(4); ca = np.eye(4); ca[0, 3] = 100
    anchors = ('image:a', 'image:b')
    link = CoordinateLink(anchors[1], anchors[0], 'frame:image:b', 'frame:image:a',
                          RigidTransform(translation=(-100, 0, 0)))
    result, m = run([[[1, 1, 0]]], [[[3, 3, 0]]], ra, ca, anchors=anchors, link=link)
    assert m['dice'].value == 1 and m['hd100_mm'].value == 0
    assert result.geometry.translation == (-100., 0., 0.)
    assert 'rigid alignment' in result.geometry.basis
    assert result.comparison.grid.matrix[0, 3] == 100  # original retained


@pytest.mark.parametrize('same_grid', [False, True])
def test_unvalidated_spatial_relation_never_guessed(same_grid):
    ca = np.eye(4); ca[0, 3] = 0 if same_grid else 1
    result, m = run([[[1, 0]]], [[[3, 0]]], ca=ca, anchors=('image:a', 'image:b'))
    assert result.pairs[0].status == 'unavailable'
    assert all(v.value is None and v.reason == 'spatial_relationship_not_validated' for v in m.values())
    assert result.geometry.rotation == ()
    assert decode_comparison_result(json.loads(json.dumps(result.to_dict()))) == result


def test_unreviewed_saved_geometry_is_unavailable():
    from piriview.imaging.segmentation_geometry import GeometryRepairProvenance
    prepared, case, selection = inputs([[[1, 0]]], [[[3, 0]]])
    mask = prepared.segmentation.get('seg:comp')
    provenance = GeometryRepairProvenance('retained_original', mask.values.shape,
        tuple(map(tuple, mask.affine)), tuple(map(tuple, mask.affine)))
    prepared.segmentation.commit((prepared.segmentation.get('seg:ref'), replace(mask, geometry_provenance=provenance)), replace_workspace=True)
    result = calculate_comparison(prepared, case, selection, USER, surface_tolerance_mm=1)
    assert all(m.reason == 'spatial_relationship_not_validated' for m in result.metrics)


def test_outlier_hd100_vs_hd95_and_symmetry():
    left = np.zeros((16, 16, 40), np.uint8); left[1:11, 1:11, 1:11] = 1
    right = left*3; right[5, 5, 30] = 3
    _, a = run(left, right)
    _, b = run((right == 3).astype(np.uint8), left*3)
    assert a['hd100_mm'].value == 20
    assert a['hd95_mm'].value == 0
    for key in SURFACE_METRICS:
        assert a[key].value == b[key].value


@pytest.mark.parametrize(('tolerance', 'expected'), [(1.9, 0), (2, 1/6), (3, 1)])
def test_surface_dice_translation_and_inclusive_tolerance(tolerance, expected):
    _, m = run([[[1, 0, 0, 0]]], [[[0, 0, 0, 3]]], tolerance=tolerance)
    assert m['hd100_mm'].value == 3
    assert m['surface_dice'].value == pytest.approx(expected)


def test_pair_tolerance_overrides_and_immutable_provenance():
    prepared, case, selection = inputs([[[1, 0, 0, 0, 0, 0, 2, 0, 0, 0]]],
                                       [[[0, 0, 0, 3, 0, 0, 0, 0, 0, 4]]])
    selection = replace(selection, pairs=(selection.pairs[0], LabelPair('Label 2', 2, 'Label 4', 4, 3)))
    plan = ComparisonPlan((selection,), surface_tolerance_mm=2)
    assert ComparisonPlan.from_record(json.loads(json.dumps(plan.to_record()))) == plan
    result = calculate_comparison(prepared, case, selection, USER, surface_tolerance_mm=plan.surface_tolerance_mm)
    assert [p.surface_tolerance_mm for p in result.pairs] == [2, 3]
    assert [p.metrics[-1].value for p in result.pairs] == pytest.approx([1/6, 1])
    payload = json.loads(json.dumps(result.to_dict(), allow_nan=False))
    payload['pairs'][1]['surface_tolerance_mm'] = 2
    with pytest.raises(ValueError): decode_comparison_result(payload)
    assert replace(plan, surface_tolerance_mm=9).surface_tolerance_mm == 9
    assert result.pairs[0].surface_tolerance_mm == 2


@pytest.mark.parametrize(('left', 'right', 'reason'), [([0, 0], [0, 0], 'both_empty_no_surfaces'),
    ([1, 0], [0, 0], 'one_surface_absent'), ([0, 0], [3, 0], 'one_surface_absent')])
def test_empty_native_surfaces(left, right, reason):
    result, m = run([[left]], [[right]])
    assert all(m[k].value is None and m[k].reason == reason for k in SURFACE_METRICS)
    assert m['dice'].value == (1 if reason.startswith('both') else 0)
    assert 'NaN' not in json.dumps(result.to_dict(), allow_nan=False)


def test_native_surface_presence_is_independent_of_reference_lattice_crop():
    result, m = run([[[0, 0, 0]]], [[[0, 0, 0, 0, 3]]])
    assert m['dice'].value == 1  # both empty on the reference lattice
    assert all(m[k].reason == 'one_surface_absent' for k in SURFACE_METRICS)


def test_exact_bounded_neighbours_match_brute_force(monkeypatch):
    rng = np.random.default_rng(52)
    source, target = rng.normal(size=(149, 3)), rng.normal(size=(111, 3))
    einsum = np.einsum
    tiles = []
    def bounded_einsum(expression, *arrays, **kwargs):
        if expression == 'ijk,ijk->ij':
            tiles.append(arrays[0].shape)
            assert arrays[0].shape[0] <= 128 and arrays[0].shape[1] <= 32
        return einsum(expression, *arrays, **kwargs)
    monkeypatch.setattr(np, 'einsum', bounded_einsum)
    actual = _nearest(source, target, None, [0, 0])
    assert tiles
    expected = np.linalg.norm(source[:, None] - target[None, :], axis=2).min(axis=1)
    assert actual == pytest.approx(expected, rel=1e-14, abs=1e-14)


def test_resource_limits_preserve_overlap_and_cancellation_propagates(monkeypatch):
    import piriview.quantification.comparison_geometry as geometry
    prepared, case, selection = inputs([[[1, 0]]], [[[3, 0]]])
    monkeypatch.setattr(geometry, 'MAX_SURFACE_POINTS', 1)
    result = calculate_comparison(prepared, case, selection, USER, surface_tolerance_mm=1)
    assert result.pairs[0].metrics[0].value == 1
    assert all(m.reason == 'resource_limit' for m in result.metrics[-3:])
    monkeypatch.setattr(geometry, 'MAX_SURFACE_POINTS', 2_000_000)
    monkeypatch.setattr(geometry, 'MAX_DISTANCE_PAIRS', 1)
    result = calculate_comparison(prepared, case, selection, USER, surface_tolerance_mm=1)
    assert all(m.reason == 'resource_limit' for m in result.metrics[-3:])
    result = calculate_comparison(prepared, case, selection, USER, surface_tolerance_mm=1,
                                  limits=Limits(max_work_bytes=1024))
    assert all(m.reason == 'resource_limit' for m in result.metrics)
    cancelled = Event(); cancelled.set()
    with pytest.raises(CalculationCancelled):
        calculate_comparison(prepared, case, selection, USER, cancelled, surface_tolerance_mm=1)
    calls = [0]
    def check():
        calls[0] += 1
        return calls[0] == 5
    with pytest.raises(CalculationCancelled):
        geometry.surface_metrics(prepared.segmentation.get('seg:ref'), prepared.segmentation.get('seg:comp'),
            1, 3, RigidTransform(), 1, Limits(chunk_positions=1), check)


def test_physical_job_export_history_and_failed_export_preserve_results(tmp_path):
    c = setup_batch(tmp_path, labels=())
    case, outline = _case_with_second_mask(c, tmp_path)
    ref, comp = outline.segmentations
    selection = CaseComparison(case.case_id, ref.segmentation_id, comp.segmentation_id,
        (LabelPair(ref.labels[0].name, ref.labels[0].value, comp.labels[0].name, comp.labels[0].value, 3),))
    plan = ComparisonPlan((selection,), surface_tolerance_mm=2)
    job = c.batch.create_statistics_job((case.case_id,), plan)
    from piriview.app.batch_statistics import execute_job, export_job
    record = execute_job(c.batch.store, job)
    assert record['schema_version'] == 6
    assert record['cases'][0]['status'] == 'succeeded', record
    result = read_result(job_path(c.batch.store, job), record['cases'][0])
    assert result.schema_version == 'comparison:2'
    assert result.geometry.reason is None
    retained = (job_path(c.batch.store, job)/(case.case_id+'.json')).read_bytes()
    csv_path = tmp_path/'physical.zip'; xlsx_path = tmp_path/'physical.xlsx'
    export_job(c.batch.store, job, csv_path, 'csv_zip')
    export_job(c.batch.store, job, xlsx_path, 'xlsx')
    with ZipFile(csv_path) as archive:
        rows = list(csv.DictReader(io.StringIO(archive.read('results.csv').decode('utf-8-sig'))))
        assert {r['Metric'].lstrip("'") for r in rows} >= set(SURFACE_METRICS)
        assert all(float(r['Surface tolerance mm']) == 3 for r in rows)
        assert json.loads(archive.read('analyses.json'))[0] == json.loads(json.dumps(result.to_dict()))
        assert 'dictionary.csv' in archive.namelist()
        provenance = archive.read('provenance.csv').decode()
        assert result.geometry.mapping_id in provenance
        assert 'nearest_cell_v1' in provenance or 'native_exact' in provenance
    with ZipFile(xlsx_path) as archive:
        assert b'Dictionary' in archive.read('xl/workbook.xml')
    before = csv_path.read_bytes()
    cancelled = Event(); cancelled.set()
    with pytest.raises(ValueError):
        export_job(c.batch.store, job, csv_path, 'csv_zip', overwrite=True, cancel=cancelled)
    assert csv_path.read_bytes() == before
    assert (job_path(c.batch.store, job)/(case.case_id+'.json')).read_bytes() == retained
    assert execute_job(c.batch.store, job)['cases'][0]['result_digest'] == result.result_digest


def test_tolerance_controls_and_saved_results(app, viewer, tmp_path):
    from piriview.ui.batch_statistics import BatchStatisticsDialog, ComparisonMappingDialog
    from piriview.app.batch_statistics import execute_job
    c = setup_batch(tmp_path, labels=())
    case, outline = _case_with_second_mask(c, tmp_path)
    ref, comp = outline.segmentations
    mapper = ComparisonMappingDialog(ref, comp)
    mapper.table.cellWidget(0, 0).setCurrentIndex(1)
    mapper.table.cellWidget(0, 1).setCurrentIndex(1)
    mapper.table.cellWidget(0, 3).setValue(3)
    pairs = mapper.pairs()
    reopened = ComparisonMappingDialog(ref, comp, pairs)
    assert reopened.pairs() == pairs and pairs[0].tolerance_mm == 3
    mapper.close(); reopened.close()
    actions = SimpleNamespace(batch=c.batch)
    dialog = BatchStatisticsDialog(actions, (case.case_id,))
    try:
        dialog.analysis_type.setCurrentIndex(1)
        ref_control, comp_control, _ = dialog.comparison_controls[case.case_id]
        ref_control.setCurrentIndex(ref_control.findData(ref.segmentation_id))
        comp_control.setCurrentIndex(comp_control.findData(comp.segmentation_id))
        dialog.comparison_pairs[case.case_id] = pairs
        dialog.surface_tolerance.setValue(2)
        plan = dialog.comparison_plan()
        assert plan.surface_tolerance_mm == 2
        job = c.batch.create_statistics_job((case.case_id,), plan)
        execute_job(c.batch.store, job)
        dialog.refresh_jobs(job)
        assert dialog.comparison_results.rowCount() == 1
        assert dialog.comparison_results.item(0, 13).text() == '3.0'
    finally:
        dialog.close(); dialog.deleteLater()


def test_native_exact_avoids_sampler_and_nn_preserves_large_integer_labels(monkeypatch):
    from piriview.quantification import spatial
    original = spatial.nearest_label_samples
    def forbidden(*args): raise AssertionError('Same-grid masks must not be resampled')
    monkeypatch.setattr(spatial, 'nearest_label_samples', forbidden)
    result, m = run([[[1, 0]]], [[[3, 0]]])
    assert m['dice'].value == 1
    monkeypatch.setattr(spatial, 'nearest_label_samples', original)
    from piriview.quantification.models import Grid
    grid = Grid((1, 1, 2), tuple(map(float, np.eye(4).flat)))
    raw = np.array([[[2**63+17, 2**63+19]]], np.uint64)
    sampled = original(raw, grid, np.array([[-.5, 0, 0], [.5, 0, 0], [1.5, 0, 0]]))
    assert sampled.dtype == raw.dtype
    assert sampled.tolist() == [2**63+17, 2**63+19, 0]


def test_unavailable_case_does_not_block_valid_case(tmp_path, monkeypatch):
    from piriview.app import batch_statistics
    from piriview.imaging.segmentation_geometry import GeometryRepairProvenance
    c = setup_batch(tmp_path, labels=())
    from piriview.app.batch_structure import BatchStructureDraft
    from piriview.app.importing import ImportChoice, ImportRole
    from test_file_import import write_nifti
    first, first_outline = _case_with_second_mask(c, tmp_path)
    second = next(item for item in c.batch.store.catalogue.cases if item.case_id != first.case_id)
    mask = write_nifti(tmp_path/'prediction2.nii', np.full((3,4,5),7,np.uint8))
    scan = c.scan_import([mask]); draft = BatchStructureDraft(c.batch, second.case_id)
    draft.add_segmentations(scan, (ImportChoice(scan.candidates[0].key, ImportRole.SEGMENTATION,
                                               second.bindings[0].dataset_id, True),))
    second, = draft.commit()
    pairs = []
    for case, outline in ((first, first_outline), (second, c.batch.store.case_outline(second.case_id))):
        ref, comp = outline.segmentations
        pairs.append(CaseComparison(case.case_id, ref.segmentation_id, comp.segmentation_id,
            (LabelPair(ref.labels[0].name, ref.labels[0].value, comp.labels[0].name, comp.labels[0].value),)))
    original = batch_statistics.prepare_workspace
    def prepared_with_unreviewed_first(document, resolver):
        prepared = original(document, resolver)
        if any(m.segmentation_id == pairs[0].comparison_id for m in prepared.segmentation.maps()):
            mask = prepared.segmentation.get(pairs[0].comparison_id)
            provenance = GeometryRepairProvenance('retained_original', mask.values.shape,
                tuple(map(tuple, mask.affine)), tuple(map(tuple, mask.affine)))
            prepared.segmentation.commit(tuple(replace(m, geometry_provenance=provenance)
                if m.segmentation_id == mask.segmentation_id else m for m in prepared.segmentation.maps()),
                replace_workspace=True)
        return prepared
    monkeypatch.setattr(batch_statistics, 'prepare_workspace', prepared_with_unreviewed_first)
    job = c.batch.create_statistics_job(tuple(p.case_id for p in pairs),
                                       ComparisonPlan(tuple(pairs), surface_tolerance_mm=1))
    record = batch_statistics.execute_job(c.batch.store, job)
    assert [row['status'] for row in record['cases']] == ['succeeded', 'succeeded']
    results = [read_result(job_path(c.batch.store, job), row) for row in record['cases']]
    assert results[0].pairs[0].status == 'unavailable'
    assert results[1].pairs[0].metrics[0].value == 1
    # A failure after the first retained result exists cannot replace that result.
    retained = (job_path(c.batch.store, job)/(pairs[0].case_id+'.json')).read_bytes()
    from piriview.batch.statistics import write_job
    record['cases'][0]['status'] = 'failed'
    write_job(job_path(c.batch.store, job), record)
    retried = batch_statistics.execute_job(c.batch.store, job)
    assert 'retained' in retried['cases'][0]['reason']
    assert (job_path(c.batch.store, job)/(pairs[0].case_id+'.json')).read_bytes() == retained


def test_empty_surfaces_export_as_blank_values_with_reasons(tmp_path):
    from piriview.quantification.exporting import export_comparison_collection
    result, _ = run([[[0, 0]]], [[[0, 0]]])
    row = dict(case_id=result.case_id, case_name='Empty labels', checkpoint_sha256=result.checkpoint_sha256,
               status='succeeded', reason='', run_id=result.run_id, result_digest=result.result_digest)
    path = tmp_path/'empty.zip'
    export_comparison_collection((result,), (row,), ('current',), path, USER, 'csv_zip')
    with ZipFile(path) as archive:
        rows = list(csv.DictReader(io.StringIO(archive.read('results.csv').decode('utf-8-sig'))))
    surfaces = [r for r in rows if r['Metric'].lstrip("'") in SURFACE_METRICS]
    assert len(surfaces) == 3
    assert all(r['Value'] == '' and r['Reason'].lstrip("'") == 'both_empty_no_surfaces' for r in surfaces)
