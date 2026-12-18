"""Independent CT/PET numerical and owner/persistence regression fixtures."""
from dataclasses import replace
import json
import math
from types import SimpleNamespace
import numpy as np
import pytest
from piriview.imaging.calibration import QuantitativeCalibration as Calibration, dicom_pet_calibration
from piriview.imaging.pet import PetValueUnits
from piriview.quantification.clinical import ClinicalOptions, ClinicalSampling, calculate_clinical
from piriview.quantification.models import Grid, Limits, CalculationError, CalculationCancelled, VolumeInputs
from piriview.quantification.runs import Scope
from piriview.quantification.registry import CT_METRICS,PET_METRICS
from piriview.quantification.history import requests_for,selection_key
from piriview.project.statistics import encode_archive,decode_archive
from piriview.app.statistics import binding,selected_metrics,clinical_bindings
from test_statistics_service import owners,drain,USER
from test_statistics_spatial import finished


def calibration(kind='ct_hu',**kwargs):
    return Calibration(kind,'Verified test source','tester',**kwargs)


def requests(imaging,segmentation,options=ClinicalOptions(),metrics=CT_METRICS):
    return clinical_bindings(imaging,selected_metrics(binding(imaging,segmentation,'seg',1,'image'),metrics),options)


def pure(values,labels=None,cal=None,options=ClinicalOptions(),scope=Scope('volume'),metrics=PET_METRICS,spacing=(1.,1.,1.)):
    labels=np.ones(values.shape,np.uint8) if labels is None else labels
    affine=np.diag((*spacing,1.));grid=Grid(values.shape,tuple(float(v) for v in affine.flat))
    inputs=VolumeInputs(labels,grid,values,grid,'s')
    request=SimpleNamespace(volume=SimpleNamespace(label_value=1),clinical=ClinicalSampling(options,cal),spatial=None)
    b=SimpleNamespace(request=request,source=SimpleNamespace(values=values),source_grid=grid)
    return b,inputs,scope,metrics


def run_pure(args,limits=Limits(),cancel=None):
    b,i,s,m=args
    return calculate_clinical(b,i,s,limits,cancel,m)


def test_bqml_reference_time_formula_and_original_pixels_unchanged():
    imaging,segmentation,_,_=owners();before=imaging.workspace_snapshot();pixels=imaging.loaded_dataset('image').volume
    c=calibration('pet_suvbw',source_unit='BQML',weight_kg=70,dose_bq=350e6,half_life_s=3600,elapsed_s=3600,decay_reference='START',tracer='FDG')
    assert c.factor==pytest.approx(.0004)
    imaging.set_quantitative_calibration('image',c)
    assert imaging.loaded_dataset('image').volume is pixels
    assert before.datasets[0].quantitative_calibration is None
    service,result=finished(imaging,segmentation,requests(imaging,segmentation,metrics=PET_METRICS))
    try:
        rows={m.metric_id:m for m in result.metrics}
        assert rows['suvbw_mean'].value==pytest.approx(5.5*.0004)
        assert rows['suvbw_max'].value==pytest.approx(11*.0004)
        assert rows['pet_mtv_ml'].value==pytest.approx(.012)
        assert rows['pet_tlg'].value==pytest.approx(5.5*.0004*.012)
        assert rows['suvbw_peak'].reason=='incomplete_peak_sphere_coverage'
        assert decode_archive(encode_archive(service.archive))==service.archive
        assert requests_for(result)[0].clinical.calibration==c
        changed=replace(c,weight_kg=80)
        imaging.set_quantitative_calibration('image',changed)
        assert service.freshness(result.run_id)=='stale'
        with pytest.raises(CalculationError,match='stale_calibration'):
            service.inputs.capture(requests_for(result))
    finally:service.close();drain(service)


def test_ct_range_inclusive_and_fraction_uses_finite_denominator():
    values=np.array([[[-30.,-29.,0.,150.,151.,np.nan]]])
    result,reasons=run_pure(pure(values,cal=calibration(),metrics=CT_METRICS))
    assert result['ct_range_count']==3
    assert result['ct_range_fraction']==pytest.approx(3/5)
    assert reasons['ct_range_volume_mm3']=='nonfinite_region'
    assert reasons['ct_range_area_mm2']=='nonfinite_region'


@pytest.mark.parametrize('mode,threshold,expected', [('selected_region',2.5,4),('absolute_suv',2.5,2),('percent_max',50,3)])
def test_fdg_region_threshold_mtv_and_tlg(mode,threshold,expected):
    values=np.array([[[1.,2.,3.,4.]]])
    options=ClinicalOptions(pet_region=mode,pet_threshold=threshold)
    result,reasons=run_pure(pure(values,cal=calibration('pet_suvbw',source_unit='SUVbw',tracer='FDG'),options=options,spacing=(2,3,4)))
    assert result['pet_mtv_ml']==pytest.approx(expected*24/1000)
    assert result['pet_tlg']==pytest.approx(sum(range(5-expected,5))*24/1000)
    assert result['suvbw_mean']==2.5 and result['suvbw_max']==4.


@pytest.mark.parametrize('spacing',[(1.,1.,1.),(2.,1.5,1.)])
def test_suvpeak_constant_sphere_and_affine_ramp(spacing):
    z,y,x=np.indices((23,23,23));labels=np.zeros(z.shape,np.uint8);labels[10:13,10:13,10:13]=1
    c=calibration('pet_suvbw',source_unit='SUVbw')
    result,reasons=run_pure(pure(np.full(z.shape,8.),labels,c,spacing=spacing))
    assert result['suvbw_peak']==pytest.approx(8.)
    assert reasons['pet_mtv_ml']=='fdg_confirmation_required'
    # Linear fields integrate to the sphere-centre value; maximum centre is (12,12,12).
    field=2*x*spacing[0]+3*y*spacing[1]+z*spacing[2]
    result,_=run_pure(pure(field,labels,c,spacing=spacing))
    assert result['suvbw_peak']==pytest.approx(12*(2*spacing[0]+3*spacing[1]+spacing[2]))


def test_suvpeak_rejects_partial_sphere_and_nonfinite_support():
    values=np.ones((21,21,21));labels=np.zeros(values.shape,np.uint8);labels[10,10,6]=1
    c=calibration('pet_suvbw',source_unit='SUVbw')
    result,reasons=run_pure(pure(values,labels,c))
    assert 'suvbw_peak' not in result and reasons['suvbw_peak']=='incomplete_peak_sphere_coverage'
    labels[:]=0;labels[10,10,10]=1;values[10,10,11]=np.nan
    _,reasons=run_pure(pure(values,labels,c));assert reasons['suvbw_peak']=='nonfinite_peak_sphere'


def test_unknown_calibration_and_empty_region_not_zero_suv():
    values=np.zeros((2,2,2));_,reasons=run_pure(pure(values))
    assert set(reasons.values())=={'calibration_required'}
    rows,reasons=run_pure(pure(values,np.zeros(values.shape,np.uint8),calibration('pet_suvbw',source_unit='SUVbw',tracer='FDG')))
    assert rows['pet_mtv_ml']==0 and rows['pet_tlg']==0
    assert reasons['suvbw_mean']=='empty_region'


def test_peak_limits_and_cancellation():
    values=np.ones((21,21,21));labels=np.zeros(values.shape,np.uint8);labels[10,10,10]=1
    args=pure(values,labels,calibration('pet_suvbw',source_unit='SUVbw'))
    _,reasons=run_pure(args,Limits(max_work_bytes=1024**2))
    assert reasons['suvbw_peak']=='resource_limit'
    with pytest.raises(CalculationCancelled):run_pure(args,cancel=lambda:True)


def test_ct_full_affine_area_and_volume_selection_reuse():
    imaging,segmentation,_,_=owners();imaging.set_quantitative_calibration('image',calibration())
    r=requests(imaging,segmentation,ClinicalOptions(3,7,'Custom'))
    service,result=finished(imaging,segmentation,r)
    try:
        rows={m.metric_id:m for m in result.metrics}
        assert rows['ct_range_count'].value==5 and rows['ct_range_volume_mm3'].value==5
        assert rows['ct_range_fraction'].value==pytest.approx(5/12)
        assert service.matching_result(r) is result
        changed=requests(imaging,segmentation,ClinicalOptions(4,7,'Custom'))
        assert selection_key(changed,inputs_only=True)!=selection_key(r,inputs_only=True)
        assert service.matching_result(changed) is None
    finally:service.close();drain(service)


def dicom():
    from pydicom.dataset import Dataset
    d=Dataset();d.SeriesType=['STATIC','IMAGE'];d.CorrectedImage=['ATTN','DECY'];d.DecayCorrection='START'
    d.RescaleSlope=2;d.RescaleIntercept=0;d.PatientWeight=70
    d.SeriesDate=d.AcquisitionDate='20260920';d.SeriesTime=d.AcquisitionTime='003000'
    radio=Dataset();radio.RadionuclideTotalDose=350e6;radio.RadionuclideHalfLife=3600
    radio.RadiopharmaceuticalStartDateTime='20260919233000';radio.Radiopharmaceutical='FDG'
    d.RadiopharmaceuticalInformationSequence=[radio]
    return d


def test_dicom_midnight_reference_and_admin_without_double_decay():
    d=dicom();c=dicom_pet_calibration(d,PetValueUnits('BQML'))
    assert c.elapsed_s==3600 and c.factor==pytest.approx(.0004)
    d.DecayCorrection='ADMIN';c=dicom_pet_calibration(d,PetValueUnits('BQML'))
    assert c.elapsed_s==0 and c.factor==pytest.approx(.0002)


@pytest.mark.parametrize('bad', ['dose','weight','half','injection','time','decay','correction','dynamic','enhanced','units','suvtype'])
def test_ambiguous_pet_is_unavailable(bad):
    d=dicom();u=PetValueUnits('BQML')
    if bad=='dose':d.RadiopharmaceuticalInformationSequence[0].RadionuclideTotalDose=0
    if bad=='weight':del d.PatientWeight
    if bad=='half':d.RadiopharmaceuticalInformationSequence[0].RadionuclideHalfLife=0
    if bad=='injection':del d.RadiopharmaceuticalInformationSequence[0].RadiopharmaceuticalStartDateTime
    if bad=='time':d.SeriesTime='013000'
    if bad=='decay':d.DecayCorrection='NONE'
    if bad=='correction':d.CorrectedImage=['DECY']
    if bad=='dynamic':d.SeriesType=['DYNAMIC','IMAGE']
    if bad=='enhanced':d.NumberOfFrames=3
    if bad=='units':u=PetValueUnits('CNTS')
    if bad=='suvtype':u=PetValueUnits('GML','LBM')
    assert dicom_pet_calibration(d,u) is None


@pytest.mark.parametrize('kwargs',[{'weight_kg':0},{'dose_bq':-1},{'half_life_s':0},{'elapsed_s':float('nan')},{'decay_reference':'NONE'},{'decay_reference':'ADMIN','elapsed_s':1}])
def test_invalid_calibration_is_rejected(kwargs):
    fields=dict(source_unit='BQML',weight_kg=70,dose_bq=350e6,half_life_s=3600,elapsed_s=60,decay_reference='START')
    fields.update(kwargs)
    with pytest.raises(ValueError):calibration('pet_suvbw',**fields)


def test_mapped_pet_uses_mask_lattice_and_rejects_incomplete_support():
    from test_statistics_spatial import pair
    from piriview.imaging.transforms import RigidTransform
    imaging,segmentation=pair()
    imaging.set_quantitative_calibration('target',calibration('pet_suvbw',source_unit='SUVbw',tracer='FDG'))
    def mapped():
        return clinical_bindings(imaging,selected_metrics(binding(imaging,segmentation,'seg',1,'target'),(*PET_METRICS,'volume_mm3')),ClinicalOptions())
    service,result=finished(imaging,segmentation,mapped(),limits=Limits(chunk_positions=2))
    try:
        rows={r.metric_id:r for r in result.metrics}
        assert rows['suvbw_mean'].value==106
        assert rows['pet_mtv_ml'].value==pytest.approx(.012)
        assert rows['pet_tlg'].value==pytest.approx(1.272)
        imaging.set_pair_alignment('image','target',RigidTransform(translation=(1.,0.,0.)),catalog_revision=imaging.catalog_revision,alignment_revision=imaging.alignment_revision)
        run=service.submit(mapped(),USER);drain(service);rows={r.metric_id:r for r in service.result(run).metrics}
        assert rows['volume_mm3'].value==12
        assert all(rows[k].reason=='incomplete_coverage' for k in PET_METRICS)
    finally:service.close();drain(service)


def test_real_oblique_ct_plane_area_and_nonapplicable_volume():
    from dataclasses import asdict
    from test_statistics_spatial import pair
    from piriview.core.oblique import ObliqueStack
    from piriview.navigation.service import NavigationService
    from piriview.app.statistics import analysis_bindings
    imaging,segmentation=pair();imaging.set_quantitative_calibration('target',calibration())
    stack=ObliqueStack((1.,.5,.5),(1.,0.,0.),(0.,math.sqrt(.5),math.sqrt(.5)),(2,3),.5,1.,0.,1)
    nav=NavigationService(1);nav.assign_series(0,0,dict(dataset_id='image',orientation='oblique',oblique=asdict(stack),slice=0,slice_count=1));nav.select_cell(0)
    r=analysis_bindings(imaging,segmentation,nav,(('seg',1),),'target','oblique_plane')
    r=clinical_bindings(imaging,selected_metrics(r,CT_METRICS),ClinicalOptions(0,200,'All'))
    service,result=finished(imaging,segmentation,r)
    try:
        rows={m.metric_id:m for m in result.metrics}
        assert rows['ct_range_count'].value==6 and rows['ct_range_count'].unit_code=='pixel'
        assert rows['ct_range_area_mm2'].value==pytest.approx(1.5)
        assert rows['ct_range_volume_mm3'].reason=='not_applicable_to_scope'
    finally:service.close();drain(service)


@pytest.mark.parametrize('enhanced',[False,True])
def test_real_ct_loader_requires_consistent_applied_hu(tmp_path,enhanced):
    import pydicom
    from test_mpr_dicom import write_spatial_series
    from piriview.imaging.service import ImagingService
    identity=write_spatial_series(tmp_path,enhanced=enhanced)
    for path in tmp_path.glob('*.dcm'):
        ds=pydicom.dcmread(path)
        if enhanced:
            for frame in ds.PerFrameFunctionalGroupsSequence:frame.PixelValueTransformationSequence[0].RescaleType='HU'
        else:ds.RescaleType='HU'
        ds.save_as(path,enforce_file_format=True)
    imaging=ImagingService();imaging.discover_dicom_folder(tmp_path);loaded=imaging.load_series(identity)
    assert loaded.value_semantics.unit_code=='HU'
    assert loaded.volume[0,0,0]==-1000
    path=next(tmp_path.glob('*.dcm'));ds=pydicom.dcmread(path)
    if enhanced:ds.PerFrameFunctionalGroupsSequence[0].PixelValueTransformationSequence[0].RescaleType='US'
    else:ds.RescaleType='US'
    ds.save_as(path,enforce_file_format=True)
    imaging=ImagingService();imaging.discover_dicom_folder(tmp_path)
    assert imaging.load_series(identity).value_semantics.unit_code=='source_value'


def test_real_pet_loader_requires_series_wide_calibration_agreement(tmp_path):
    import pydicom
    from test_pet_loading import write_pet_series
    from piriview.imaging.service import ImagingService
    identity=write_pet_series(tmp_path)
    for path in tmp_path.glob('*.dcm'):
        ds=pydicom.dcmread(path)
        for element in dicom():ds[element.tag]=element
        ds.save_as(path,enforce_file_format=True)
    imaging=ImagingService();imaging.discover_dicom_folder(tmp_path);loaded=imaging.load_series(identity)
    assert loaded.quantitative_calibration.factor==pytest.approx(.0004)
    path=next(tmp_path.glob('*.dcm'));ds=pydicom.dcmread(path);ds.PatientWeight=60;ds.save_as(path,enforce_file_format=True)
    imaging=ImagingService();imaging.discover_dicom_folder(tmp_path)
    assert imaging.load_series(identity).quantitative_calibration is None


def test_actual_exports_retain_calibration_range_and_method(tmp_path):
    import zipfile
    from piriview.quantification.exporting import export_csv_package,export_xlsx
    imaging,segmentation,_,_=owners();imaging.set_quantitative_calibration('image',calibration())
    service,result=finished(imaging,segmentation,requests(imaging,segmentation))
    try:
        for fn,name in ((export_csv_package,'clinical.zip'),(export_xlsx,'clinical.xlsx')):
            fn(result,tmp_path/name,USER)
            with zipfile.ZipFile(tmp_path/name) as archive:
                content=b'\n'.join(archive.read(n) for n in archive.namelist())
                assert b'clinical_sampling' in content and b'Verified test source' in content
                assert b'ct_range_volume_mm3' in content and b'Muscle range' in content
    finally:service.close();drain(service)


def test_format29_migration_does_not_rewrite_old_result_digests():
    from piriview.project import ProjectDocument
    from piriview.project.codec import to_manifest
    from piriview.project.migrations import migrate_project_dict
    imaging,segmentation,_,_=owners();service,result=finished(imaging,segmentation,binding(imaging,segmentation,'seg',1,'image'))
    try:
        payload=json.loads(json.dumps(to_manifest(replace(ProjectDocument(),analyses=service.archive))))
        payload['project_format_version']=29;payload['analyses']['schema_version']='4.0'
        migrated=migrate_project_dict(payload)
        assert migrated['project_format_version']==46 and payload['project_format_version']==29
        assert decode_archive(migrated['analyses']).records[0].result.result_digest==result.result_digest
    finally:service.close();drain(service)


def test_corrupt_clinical_provenance_rejected():
    imaging,segmentation,_,_=owners();imaging.set_quantitative_calibration('image',calibration())
    service,result=finished(imaging,segmentation,requests(imaging,segmentation))
    try:
        payload=json.loads(json.dumps(encode_archive(service.archive)))
        extensions=payload['records'][0]['result']['spec']['extensions']
        clinical=next(e for e in extensions if e[0]=='clinical_sampling_v1')
        clinical[1][0][3][1][0]='guessed_unit'
        with pytest.raises(ValueError):decode_archive(payload)
    finally:service.close();drain(service)


def test_peak_sphere_physical_volume_against_quadratic_integral():
    z,y,x=np.indices((23,23,23));values=((x-11)**2+(y-11)**2+(z-11)**2).astype(float)
    labels=np.zeros(values.shape,np.uint8);labels[11,11,11]=1
    result,_=run_pure(pure(values,labels,calibration('pet_suvbw',source_unit='SUVbw')))
    # Continuous ball mean squared radius is 3 R^2 / 5; discrete 1 mm quadrature
    # is explicitly approximate, bounded here against the independent integral.
    expected=3/5*(3*1000/(4*math.pi))**(2/3)
    assert result['suvbw_peak']==pytest.approx(expected,rel=.03)


def test_calibration_change_respects_catalog_barrier_atomically():
    imaging,_,_,_=owners();before=imaging.workspace_snapshot();revision=imaging.catalog_revision
    def blocked():raise RuntimeError('active job')
    imaging.add_catalog_barrier(blocked)
    with pytest.raises(ValueError,match='active job'):
        imaging.set_quantitative_calibration('image',calibration())
    assert imaging.catalog_revision==revision
    assert imaging.loaded_dataset('image') is before.datasets[0]


def test_clinical_histogram_preview_and_apply_keep_calibration_and_metrics():
    imaging,segmentation,_,_=owners();imaging.set_quantitative_calibration('image',calibration())
    service,result=finished(imaging,segmentation,requests(imaging,segmentation))
    try:
        changed=tuple(replace(r,histogram=replace(r.histogram,bin_count=3)) for r in requests_for(result))
        run=service.submit(changed,USER,preview_of=result.run_id);drain(service)
        preview=service.result(run)
        assert preview.metrics==result.metrics
        assert requests_for(preview)[0].clinical==requests_for(result)[0].clinical
        assert len(preview.histograms[0].counts)==3
    finally:service.close();drain(service)
