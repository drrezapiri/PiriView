"""STAT-11 refinements: large exact peak, source-specific fusion/filter provenance."""
from dataclasses import replace
from types import SimpleNamespace
import json
import math
import numpy as np
import pytest
from piriview.app.statistics import analysis_bindings,selected_metrics,clinical_bindings,sources
from piriview.core.display import PetDisplay
from piriview.navigation.service import NavigationService
from piriview.quantification.clinical import ClinicalOptions,ClinicalSampling,legacy_suv_peak
from piriview.quantification.peak import suv_peak
from piriview.quantification.models import Grid,Limits,CalculationCancelled
from piriview.quantification.registry import FILTERED_METRICS,STANDARD_PET_METRICS
from piriview.quantification.history import requests_for,selection_key
from piriview.project.statistics import encode_archive,decode_archive
from test_statistics_clinical import pure,run_pure,calibration
from test_statistics_spatial import pair,finished
from test_statistics_service import drain,USER


def fusion_pair():
    imaging,segmentation=pair()
    imaging.set_quantitative_calibration('image',calibration())
    imaging.set_quantitative_calibration('target',calibration('pet_suvbw',source_unit='SUVbw',tracer='other'))
    fusion=imaging.add_fusion('image','target',description='Test fusion',window_center=40,window_width=400,pet_display=PetDisplay(0.,10.))
    nav=NavigationService(1)
    nav.assign_series(0,0,dict(dataset_id=fusion.dataset_id,orientation='axial',slice=0,slice_count=2));nav.select_cell(0)
    return imaging,segmentation,nav,fusion


def fusion_requests(imaging,segmentation,nav,fusion,options=ClinicalOptions()):
    bindings=analysis_bindings(imaging,segmentation,nav,(('seg',1),),fusion.dataset_id)
    bindings=selected_metrics(bindings,('mean','maximum','volume_mm3','histogram_entropy'))
    return clinical_bindings(imaging,bindings,options,automatic_pet=True)


def test_fusion_independent_sources_filters_histograms_and_reopen(tmp_path):
    imaging,segmentation,nav,fusion=fusion_pair()
    choices,preferred=sources(imaging,segmentation,'seg',1,nav)
    assert preferred==fusion.dataset_id
    options=ClinicalOptions(primary_range=(3.,7.,'source'),secondary_range=(105.,110.,'SUVbw'))
    requests=fusion_requests(imaging,segmentation,nav,fusion,options)
    assert len(requests)==2 and {r.histogram.mode for r in requests}=={'per_source_equal_width'}
    assert requests[0].clinical.source_range==options.primary_range
    assert requests[1].clinical.source_range==options.secondary_range
    service,result=finished(imaging,segmentation,requests)
    try:
        keys={s.dataset_id:s.source_key for s in result.spec.sources}
        def row(source,metric):return next(r for r in result.metrics if r.source_key==keys[source] and r.metric_id==metric)
        assert row('image','mean').value==5.5
        assert row('target','mean').value==106
        assert row('image','filtered_mean').value==5
        assert row('image','filtered_count').value==5
        assert row('target','suvbw_mean').value==106
        assert row('target','pet_volume_ml').value==pytest.approx(.012)
        assert row('target','pet_uptake_volume').value==pytest.approx(1.272)
        assert row('image','suvbw_mean').reason=='incompatible_calibration'
        assert len(result.histograms)==2
        assert result.histograms[0].edges[-1]<result.histograms[1].edges[0]
        assert decode_archive(encode_archive(service.archive))==service.archive
        assert selection_key(requests_for(result))==selection_key(requests)
        changed=fusion_requests(imaging,segmentation,nav,fusion,replace(options,secondary_range=(106.,110.,'SUVbw')))
        assert selection_key(requests,inputs_only=True)!=selection_key(changed,inputs_only=True)
        assert service.matching_result(changed) is None
        # Export exact original + filtered source measurements and provenance.
        from piriview.quantification.exporting import export_csv_package
        from zipfile import ZipFile
        destination=tmp_path/'fusion.zip'
        export_csv_package(result,destination,USER)
        with ZipFile(destination) as archive:
            csv=archive.read('results_long.csv').decode()
            assert 'Filtered mean' in csv and 'PET uptake × volume' in csv
            assert 'Original' in csv and 'Target' in csv
            evidence=archive.read('analysis.json').decode()
            assert keys['image'] in evidence and keys['target'] in evidence
        from piriview.quantification.runs import HistogramSpec
        preview=service.submit(tuple(replace(b,histogram=HistogramSpec('per_source_equal_width',bin_count=8)) for b in requests_for(result)),USER,preview_of=result.run_id)
        drain(service)
        assert service.status(preview).state=='succeeded'
        assert all(len(h.counts)==8 for h in service.result(preview).histograms)
        assert all(next(m for m in result.metrics if (m.source_key,m.metric_id)==(r.source_key,r.metric_id)).value==r.value for r in service.result(preview).metrics if r.metric_id!='histogram_entropy')
    finally:service.close();drain(service)


@pytest.mark.parametrize('tracer',['unknown','other','FDG'])
def test_neutral_pet_volume_and_integral_are_available_for_every_tracer(tracer):
    values=np.array([[[1.,2.,3.,4.]]])
    result,reasons=run_pure(pure(values,cal=calibration('pet_suvbw',source_unit='SUVbw',tracer=tracer),
        options=ClinicalOptions(pet_region='percent_max',pet_threshold=50),metrics=STANDARD_PET_METRICS,spacing=(2,3,4)))
    assert result['pet_volume_ml']==pytest.approx(.072)
    assert result['pet_uptake_volume']==pytest.approx(.216)
    assert result['suvbw_mean']==2.5


def test_filters_are_independent_of_whole_region_values_and_require_explicit_suv():
    args=pure(np.array([[[0.,1.,2.,3.,np.nan]]]),metrics=FILTERED_METRICS)
    b,i,s,m=args
    b.request.clinical=ClinicalSampling(ClinicalOptions(),None,(1.,2.,'source'))
    result,reasons=run_pure(args)
    assert result['filtered_count']==2 and result['filtered_fraction']==.5
    assert result['filtered_mean']==1.5 and reasons['filtered_volume_mm3']=='nonfinite_region'
    b.request.clinical=replace(b.request.clinical,source_range=(1.,2.,'SUVbw'))
    assert set(run_pure(args)[1].values())=={'calibration_required'}


@pytest.mark.parametrize('basis',[np.diag((2.,3.,4.)),np.array([[-2.,.3,.1],[0,2.,.2],[0,0,3.]])])
def test_stencil_peak_matches_original_quadrature_for_nonuniform_fields(basis):
    rng=np.random.default_rng(24);values=rng.uniform(0,20,(19,20,21));labels=np.zeros(values.shape,np.uint8);labels[8:11,8:11,8:11]=1
    b,i,s,m=pure(values,labels,calibration('pet_suvbw',source_unit='SUVbw'))
    affine=np.eye(4);affine[:3,:3]=basis;grid=Grid(values.shape,tuple(float(v) for v in affine.flat))
    b.source_grid=grid;i=replace(i,region_grid=grid,source_grid=grid)
    original=legacy_suv_peak(b,i,Limits(),None,1)
    assert suv_peak(b,i,Limits(),None,1)==pytest.approx(original,rel=1e-12,abs=1e-12)


def test_mapped_peak_matches_original_without_smoothing_then_interpolating():
    from piriview.quantification.spatial import SpatialSampling
    from piriview.imaging.transforms import RigidTransform
    rng=np.random.default_rng(22);values=rng.uniform(0,20,(24,24,24));labels=np.zeros(values.shape,np.uint8);labels[10:12,10:12,10:12]=1
    b,i,s,m=pure(values,labels,calibration('pet_suvbw',source_unit='SUVbw'))
    angle=.11;rotation=(math.cos(angle),-math.sin(angle),0.,math.sin(angle),math.cos(angle),0.,0.,0.,1.)
    b.request.spatial=SpatialSampling('anchor',rotation,(.25,-.12,.15),'Test reviewed mapping',i.region_grid)
    expected=legacy_suv_peak(b,i,Limits(),None,1)
    assert suv_peak(b,i,Limits(),None,1)==pytest.approx(expected,rel=1e-12)
    with pytest.raises(CalculationCancelled):suv_peak(b,i,Limits(),lambda:True,1)


def test_large_peak_above_previous_work_limit_with_small_scratch_budget():
    # 551,368 centres: larger than the user's 536,527-position segmentation.
    values=np.full((88,88,88),8.,dtype=np.float32);labels=np.zeros(values.shape,np.uint8);labels[3:-3,3:-3,3:-3]=1
    b,i,s,m=pure(values,labels,calibration('pet_suvbw',source_unit='SUVbw'),spacing=(4.,4.,4.))
    assert np.count_nonzero(labels)==551368
    limits=Limits(chunk_positions=8192,max_work_bytes=8*1024**2)
    assert suv_peak(b,i,limits,None,1)==pytest.approx(8.)
    assert not np.any(values!=8)


def test_format30_migration_keeps_legacy_calculation_and_filter_presets():
    from piriview.project import ProjectDocument
    from piriview.project.codec import to_manifest
    from piriview.project.migrations import migrate_project_dict
    imaging,segmentation,nav,fusion=fusion_pair()
    bindings=clinical_bindings(imaging,selected_metrics(analysis_bindings(imaging,segmentation,nav,(('seg',1),),'target'),('suvbw_mean',)),ClinicalOptions(method='clinical_v1'))
    service,result=finished(imaging,segmentation,bindings)
    try:
        payload=json.loads(json.dumps(to_manifest(replace(ProjectDocument(),analyses=service.archive))))
        payload['project_format_version']=30;payload['analyses']['schema_version']='5.0'
        migrated=migrate_project_dict(payload)
        assert migrated['analyses']['records']==payload['analyses']['records']
        assert decode_archive(migrated['analyses']).records[0].result.result_digest==result.result_digest
        assert selection_key(requests_for(result))==selection_key(bindings)
        assert len(bindings[0].clinical.record())==2
    finally:service.close();drain(service)


def test_saved_roi_fusion_uses_separate_original_sources_and_histograms():
    from piriview.measurements.models import RoiAnnotation,MeasurementView,MeasurementDisplay
    from piriview.measurements.recall import geometry_for_view
    from piriview.measurements.service import MeasurementService
    from piriview.app.statistics import measurement_binding
    from piriview.quantification.service import StatisticsService
    from piriview.quantification.adapters import OwnerInputs
    imaging,segmentation,nav,fusion=fusion_pair()
    view=MeasurementView('axial',0,display=MeasurementDisplay())
    plane=geometry_for_view(imaging.loaded_dataset('image'),view)
    points=tuple(plane.geometry.patient_point(r,c) for r,c in ((-.4,-.4),(-.4,2.4),(1.4,2.4),(1.4,-.4)))
    item=RoiAnnotation('roi','image','Saved ROI',plane,points,view=view)
    measurements=MeasurementService(USER);measurements.restore((item,))
    bindings=clinical_bindings(imaging,selected_metrics(measurement_binding(imaging,measurements,'roi',fusion.dataset_id),('mean','area_mm2')),ClinicalOptions(),automatic_pet=True)
    service=StatisticsService(OwnerInputs(imaging,segmentation,measurements));service.DEBOUNCE_SECONDS=0
    try:
        run=service.submit(bindings,USER);drain(service)
        assert service.status(run).state=='succeeded',service.status(run)
        result=service.result(run)
        assert len(result.spec.sources)==len(result.histograms)==2
        assert [m.value for m in result.metrics if m.metric_id=='mean']==[2.5,103.5]
        assert decode_archive(encode_archive(service.archive))==service.archive
    finally:service.close();drain(service)


def test_mapped_peak_reports_progress_and_cancels_during_sampling():
    from piriview.quantification.spatial import SpatialSampling
    values=np.full((24,24,24),3.,np.float32)
    labels=np.zeros(values.shape,np.uint8);labels[9:15,9:15,9:15]=1
    b,i,_,_=pure(values,labels,calibration('pet_suvbw',source_unit='SUVbw'))
    angle=.03
    b.request.spatial=SpatialSampling('anchor',(math.cos(angle),-math.sin(angle),0.,math.sin(angle),math.cos(angle),0.,0.,0.,1.),(.1,.2,.3),'Reviewed mapping',i.region_grid)
    updates=[]
    limits=Limits(chunk_positions=1024,max_work_bytes=8*1024**2)
    assert suv_peak(b,i,limits,None,1,progress=updates.append)==pytest.approx(3.)
    assert updates==sorted(updates) and updates[-1]==1
    assert len(set(updates))>4
    updates.clear()
    with pytest.raises(CalculationCancelled):
        suv_peak(b,i,limits,lambda:bool(updates and updates[-1]>.45),1,progress=updates.append)
    assert updates[-1]<1


def test_fusion_progress_reserves_work_for_clinical_metrics(monkeypatch):
    from piriview.quantification.adapters import OwnerInputs
    from piriview.quantification.scopes import calculate_binding
    from piriview.quantification import clinical
    imaging,segmentation,nav,fusion=fusion_pair()
    requests=fusion_requests(imaging,segmentation,nav,fusion)
    captured=OwnerInputs(imaging,segmentation).capture(requests,Limits())
    updates=[];seen=[]
    original=clinical.calculate_clinical
    def checked(*args,**kwargs):
        # Core, geometry and histogram have finished; clinical work is still pending.
        seen.append(updates[-1])
        assert 0<updates[-1]<.6
        return original(*args,**kwargs)
    monkeypatch.setattr(clinical,'calculate_clinical',checked)
    for binding in captured:
        updates.clear()
        calculate_binding(binding,None,updates.append,limits=Limits())
        assert updates==sorted(updates) and updates[-1]==1
    assert len(seen)==2
