"""Independent geometry oracles, selective work and discardable histogram edits."""
from dataclasses import replace
from itertools import product
import json
import math
import numpy as np
import pytest
from piriview.quantification.models import Limits, MetricRequest, CalculationCancelled
from piriview.quantification.registry import GEOMETRY_METRICS, DEFAULT_METRICS
from piriview.quantification.geometry import calculate_geometry, _diameter
from piriview.quantification.history import requests_for, result_groups
from piriview.quantification.runs import HistogramSpec
from piriview.project.statistics import encode_archive, decode_archive
from test_statistics_service import service, request, drain, USER
from test_statistics_distribution import completed, extended


@pytest.mark.parametrize('basis', [np.diag((2.,3.,4.)), np.array([[-2.,1.,.2],[0.,3.,.5],[0.,0.,4.]])])
def test_geometry_matches_explicit_cell_faces_and_exhaustive_corner_oracle(basis):
    labels=np.zeros((3,4,5),np.uint8); labels[0,0,0]=1; labels[1:,1:3,1:4]=1
    affine=np.eye(4); affine[:3,:3]=basis; affine[:3,3]=(10,-20,30)
    values,reasons=calculate_geometry(labels,1,affine,GEOMETRY_METRICS,Limits(chunk_positions=7))
    cells=np.argwhere(labels==1)[:,::-1]
    corners=np.unique(np.array([xyz+offset for xyz in cells for offset in product((-.5,.5),repeat=3)]),axis=0) @ basis.T
    expected=max(np.linalg.norm(a-b) for a in corners for b in corners)
    assert values['maximum_3d_diameter_mm']==pytest.approx(expected)
    centroid=cells.mean(axis=0)@basis.T+affine[:3,3]
    assert [values[f'centroid_{axis}_mm'] for axis in 'xyz']==pytest.approx(centroid)
    cells_set={tuple(x) for x in cells}; surface=0.
    for cell in cells:
        for axis in range(3):
            a,b=[i for i in range(3) if i!=axis]
            for sign in (-1,1):
                neighbor=cell.copy(); neighbor[axis]+=sign
                if tuple(neighbor) not in cells_set: surface+=np.linalg.norm(np.cross(basis[:,a],basis[:,b]))
    assert values['surface_area_mm2']==pytest.approx(surface)
    volume=len(cells)*abs(np.linalg.det(basis))
    assert values['sphericity']==pytest.approx(math.pi**(1/3)*(6*volume)**(2/3)/surface)
    assert values['surface_volume_ratio']==pytest.approx(surface/volume)
    assert not reasons


def test_surface_counts_internal_cavity_and_empty_cancellation_limits():
    labels=np.ones((3,3,3),np.uint8); labels[1,1,1]=0
    values,_=calculate_geometry(labels,1,np.eye(4),GEOMETRY_METRICS,Limits())
    assert values['surface_area_mm2']==60
    assert values['maximum_3d_diameter_mm']==pytest.approx(math.sqrt(27))
    _,reasons=calculate_geometry(labels*0,1,np.eye(4),GEOMETRY_METRICS,Limits())
    assert set(reasons.values())=={'empty_region'}
    _,reasons=calculate_geometry(labels,1,np.eye(4),GEOMETRY_METRICS,Limits(max_work_bytes=100000))
    assert set(reasons.values())=={'resource_limit'}
    with pytest.raises(CalculationCancelled):
        calculate_geometry(labels,1,np.eye(4),GEOMETRY_METRICS,Limits(),lambda:True)
    from piriview.quantification.models import CalculationError
    with pytest.raises(CalculationError,match='resource_limit'):
        _diameter(np.random.default_rng(12).normal(size=(100,3)),None,max_pairs=1)


def test_geometry_scope_and_serialization_use_original_affine(service):
    bindings=(replace(request()[0],volume=replace(request()[0].volume,metrics=tuple(MetricRequest(k) for k in GEOMETRY_METRICS))),)
    result=completed(service,bindings)
    assert all(m.status=='ok' for m in result.metrics)
    assert decode_archive(json.loads(json.dumps(encode_archive(service.archive))))==service.archive
    from piriview.quantification.runs import Scope
    scope=Scope('one','native_slice','z',(0,))
    sliced=(replace(bindings[0],scope=scope,volume=replace(bindings[0].volume,scope_id='one')),)
    result=completed(service,sliced)
    assert all(m.reason=='not_applicable_to_scope' for m in result.metrics)


def test_smaller_metric_selection_reuses_values_and_original_time(service):
    original=completed(service,extended())
    def forbidden(*args,**kwargs):raise AssertionError('no numerical work expected')
    service.compute=forbidden
    bindings=tuple(replace(b,volume=replace(b.volume,metrics=(MetricRequest('mean'),))) for b in requests_for(original))
    subset=completed(service,bindings)
    assert subset.metrics==(next(m for m in original.metrics if m.metric_id=='mean'),)
    assert subset.finished_at==original.finished_at
    assert subset.analysis_user==original.analysis_user


def test_added_metrics_compute_only_missing_values(service):
    original=completed(service,request())
    observed=[]; compute=service.compute
    def spy(spec,*args,**kwargs):
        observed.append({m.metric_id for m in spec.metrics})
        return compute(spec,*args,**kwargs)
    service.compute=spy
    result=completed(service,extended())
    assert observed and all('mean' not in keys and 'median' not in keys for keys in observed)
    assert next(m for m in original.metrics if m.metric_id=='mean') in result.metrics


def preview(service,original,bins=3,mode='fraction'):
    bindings=tuple(replace(b,histogram=HistogramSpec(bin_count=bins,normalization=mode)) for b in requests_for(original))
    run=service.submit(bindings,USER,preview_of=original.run_id)
    drain(service)
    assert service.status(run).state=='succeeded',service.status(run)
    return run,service.result(run)


@pytest.mark.parametrize('keep',[False,True])
def test_preview_apply_preserves_unrelated_values_and_versions(service,keep):
    original=completed(service,extended(histogram_bins=2))
    service.set_keep_previous_versions(keep)
    before=service.archive
    run,result=preview(service,original)
    assert service.archive==before
    assert result.histograms[0].counts==(4,4,4)
    for m in original.metrics:
        if not m.metric_id.startswith('histogram_'):assert m in result.metrics
    entropy=next(m for m in result.metrics if m.metric_id=='histogram_entropy')
    assert entropy.value==pytest.approx(math.log2(3))
    service.apply_histogram_preview(run,original.run_id,USER)
    assert service.archive.records[-1].result==result
    assert len(service.archive.records)==(2 if keep else 1)
    assert len(result_groups(service.archive))==1
    assert decode_archive(json.loads(json.dumps(encode_archive(service.archive))))==service.archive


def test_preview_rejects_changed_mask_and_never_silently_retargets(service):
    original=completed(service,extended())
    run,_=preview(service,original)
    owner=service.inputs.segmentation.get('seg')
    values=owner.values.copy(); values[0,0,0]=0
    service.inputs.segmentation.commit((replace(owner,values=values),),replace_workspace=True)
    with pytest.raises(ValueError,match='Inputs changed'):
        service.apply_histogram_preview(run,original.run_id,USER)
    with pytest.raises(ValueError,match='unchanged original'):
        service.submit(requests_for(original),USER,preview_of=original.run_id)
    assert service.archive.records[0].result==original


def test_preferences_roundtrip_and_default_distribution(tmp_path):
    from piriview.preferences.models import ApplicationPreferences
    from piriview.preferences.storage import JsonPreferencesStore
    store=JsonPreferencesStore(tmp_path/'preferences.json')
    store.path.write_text(json.dumps({'schema_version':8,'statistics_export_format':'csv_zip'}))
    initial=store.load()
    assert initial.statistics_metrics==DEFAULT_METRICS and 'skewness' in initial.statistics_metrics
    assert 'surface_area_mm2' not in initial.statistics_metrics
    selected=replace(initial,statistics_metrics=('mean','maximum_3d_diameter_mm'))
    store.save(selected); assert store.load()==selected
    with pytest.raises(ValueError):replace(initial,statistics_metrics=())


def test_names_and_legacy_metadata_are_not_guessed(service):
    from piriview.quantification.exporting import region_names,_result_rows
    result=completed(service)
    region=result.spec.regions[0].region_key
    owner=service.inputs.segmentation.get('seg')
    assert region_names(result,region)==(owner.name,owner.labels[0].name)
    old=replace(result,spec=replace(result.spec,extensions=()))
    assert region_names(old,region)==('Not recorded separately',dict(result.region_metadata)[region])
    row=_result_rows(result)[0]
    assert {'Series name','Segmentation name','Label name','Calculated at (UTC)'}<=row.keys()
    assert not {'run_id','source_key','region_key'} & row.keys()
