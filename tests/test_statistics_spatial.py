"""STAT-10 independent affine fields, sampling coverage and durable owner checks."""
from dataclasses import replace
from types import SimpleNamespace
import json
import math
import numpy as np
import pytest
from piriview.app.statistics import binding, analysis_bindings, selected_metrics, measurement_binding
from piriview.imaging.transforms import RigidTransform
from piriview.imaging.models import LoadedImageDataset
from piriview.imaging.geometry import FrameGeometry
from piriview.imaging.file_models import FileSeriesDescriptor
from piriview.imaging.workspace import ImagingWorkspace
from piriview.imaging.service import ImagingService
from piriview.quantification.adapters import OwnerInputs
from piriview.quantification.models import Grid, Limits, CalculationError, CalculationCancelled, MetricRequest, VolumeSpec
from piriview.quantification.runs import BindingRequest, Scope, HistogramSpec
from piriview.quantification.spatial import SpatialSampling, ScalarSampler, linear_samples, recorded_sampling
from piriview.quantification.scopes import calculate_binding
from piriview.quantification.service import StatisticsService
from piriview.quantification.history import requests_for, verify_archive
from piriview.project.statistics import encode_archive, decode_archive
from test_statistics_service import owners, USER, drain


def pair():
    imaging, segmentation, _, _ = owners()
    image = imaging.loaded_dataset('image')
    frames = tuple(FrameGeometry((0.,0.,float(z)), (1.,0.,0.,0.,1.,0.), (1.,1.), 'frame') for z in range(4))
    z,y,x=np.indices((4,5,6)); raw=(100+2*x+3*y+5*z).astype(float)
    target=LoadedImageDataset('target','PT','Target',raw,frame_geometries=frames)
    descriptor=FileSeriesDescriptor('target','target.nii','nifti','Target',4)
    imaging=ImagingService.from_workspace(ImagingWorkspace((*imaging.series(),descriptor),(image,target),()))
    return imaging,segmentation


def finished(imaging, segmentation, requests, **kwargs):
    service=StatisticsService(OwnerInputs(imaging,segmentation),**kwargs); service.DEBOUNCE_SECONDS=0
    run=service.submit(requests,USER); drain(service)
    assert service.status(run).state=='succeeded',service.status(run)
    return service,service.result(run)


@pytest.mark.parametrize('basis',[np.diag((2.,3.,4.)),np.array([[-2.,.3,.1],[0,3.,.2],[0,0,4.]])])
def test_linear_field_independent_full_affine_oracle(basis):
    affine=np.eye(4);affine[:3,:3]=basis;affine[:3,3]=(20,-30,10)
    grid=Grid((4,5,6),tuple(float(v) for v in affine.flat))
    z,y,x=np.indices(grid.shape_zyx);xyz=np.stack((x,y,z),axis=-1)
    points=xyz@basis.T+affine[:3,3]
    values=7+points@np.array([2.,-3.,.5])
    positions=np.array([[.2,.7,.6],[1.5,2.2,1.7],[5,4,3],[0,0,0]])@basis.T+affine[:3,3]
    sampled,covered=linear_samples(values,grid,positions)
    assert covered.all()
    assert sampled==pytest.approx(7+positions@np.array([2.,-3.,.5]),abs=1e-10)


def test_nonfinite_support_does_not_change_geometric_coverage_or_exact_neighbors():
    values=np.zeros((2,2,3));values[0,0,0]=3;values[0,0,1]=np.nan;values[1,1,2]=np.inf
    grid=Grid(values.shape,tuple(float(v) for v in np.eye(4).flat))
    sampled,covered=linear_samples(values,grid,np.array([[0,0,0],[.5,0,0],[-.1,0,0],[2,1,1]]))
    assert covered.tolist()==[True,True,False,True]
    assert sampled[0]==3 and np.isnan(sampled[1:3]).all() and np.isinf(sampled[3])


def test_reviewed_cross_source_values_histograms_exports_and_roundtrip(tmp_path):
    imaging,segmentation=pair()
    requests=selected_metrics(binding(imaging,segmentation,'seg',1,'target'),('mean','region_count','volume_mm3','sample_count','out_of_coverage_count','finite_count','histogram_entropy'))
    service,result=finished(imaging,segmentation,requests,limits=Limits(chunk_positions=2))
    try:
        rows={m.metric_id:m for m in result.metrics}
        # 3 x 2 x 2 original mask centres: x mean 1, y/z mean .5.
        assert rows['mean'].value==106
        assert rows['volume_mm3'].value==12 and rows['region_count'].value==12
        assert rows['sample_count'].value==12 and rows['out_of_coverage_count'].value==0
        assert result.histograms[0].finite_count==12
        assert result.spec.sources[0].grid.shape_zyx==(4,5,6)
        assert requests_for(result)[0].spatial==requests[0].spatial
        restored=decode_archive(json.loads(json.dumps(encode_archive(service.archive))))
        assert restored==service.archive
        assert verify_archive(restored,service.inputs)==((result.run_id,'current'),)
        assert service.submit(requests_for(result),USER)==result.run_id
        from piriview.quantification.exporting import _analysis_payload, _provenance_rows
        assert _analysis_payload(result)['spec']['spatial_sampling']
        assert any(r['record_kind']=='spatial_sampling' for r in _provenance_rows(result,{'export_id':'e'}))
    finally:service.close();drain(service)


def test_transform_translation_direction_and_incomplete_coverage_keeps_geometry():
    imaging,segmentation=pair()
    # set_pair_alignment stores overlay -> base; request needs mask/base -> overlay.
    imaging.set_pair_alignment('image','target',RigidTransform(translation=(1.,0.,0.)),catalog_revision=imaging.catalog_revision,alignment_revision=imaging.alignment_revision)
    requests=selected_metrics(binding(imaging,segmentation,'seg',1,'target'),('mean','region_count','sample_count','finite_count','excluded_count','out_of_coverage_count','volume_mm3','surface_area_mm2'))
    service,result=finished(imaging,segmentation,requests)
    try:
        rows={m.metric_id:m for m in result.metrics}
        assert requests[0].spatial.translation==(-1.,0.,0.)
        assert rows['sample_count'].value==8 and rows['out_of_coverage_count'].value==4
        assert rows['excluded_count'].value==0 and rows['finite_count'].value==8
        assert rows['region_count'].value==12 and rows['volume_mm3'].value==12
        assert rows['surface_area_mm2'].value==32
        assert rows['mean'].reason=='incomplete_coverage'
        assert result.histograms[0].reason=='incomplete_coverage'
        imaging.set_pair_alignment('image','target',RigidTransform(translation=(0.,0.,0.)),catalog_revision=imaging.catalog_revision,alignment_revision=imaging.alignment_revision)
        assert service.freshness(result.run_id)=='stale'
        with pytest.raises(CalculationError,match='stale_spatial_mapping'):
            service.inputs.capture(requests_for(result))
        fresh=binding(imaging,segmentation,'seg',1,'target')
        run=service.submit(fresh,USER);drain(service)
        assert run!=result.run_id and service.status(run).state=='succeeded'
    finally:service.close();drain(service)


def test_same_anchor_different_grid_is_sampled_at_mask_centres():
    imaging,segmentation=pair();mask=segmentation.get('seg')
    affine=np.eye(4);affine[:3,:3]*=.5
    segmentation.commit((replace(mask,affine=affine),),replace_workspace=True)
    requests=binding(imaging,segmentation,'seg',1,'image')
    assert requests[0].spatial is not None
    service,result=finished(imaging,segmentation,requests)
    try:
        rows={m.metric_id:m for m in result.metrics}
        assert rows['mean'].value==2.75
        assert rows['volume_mm3'].value==pytest.approx(1.5)
    finally:service.close();drain(service)


def test_unreviewed_pair_is_rejected_even_with_identical_grids():
    imaging,segmentation=pair()
    target=imaging.loaded_dataset('target')
    frames=tuple(replace(f,frame_of_reference_uid='another') for f in target.frame_geometries)
    other=LoadedImageDataset('target','PT','Other',target.volume,frame_geometries=frames)
    imaging=ImagingService.from_workspace(ImagingWorkspace(imaging.series(),(imaging.loaded_dataset('image'),other),()))
    with pytest.raises(ValueError,match='Review'):
        binding(imaging,segmentation,'seg',1,'target')


def test_oblique_plane_uses_nearest_labels_linear_values_area_and_no_navigation_mutation():
    imaging,segmentation=pair()
    from piriview.core.oblique import ObliqueStack
    d=math.sqrt(.5)
    stack=ObliqueStack((1.,.5,.5),(1.,0.,0.),(0.,d,d),(2,3),.5,1.,0.,1)
    from dataclasses import asdict
    from piriview.navigation.service import NavigationService
    context={'dataset_id':'image','orientation':'oblique','oblique':asdict(stack),'slice':0,'slice_count':stack.count,'slab_mode':'Off'}
    nav=NavigationService(1)
    nav.assign_series(0,0,context)
    nav.select_cell(0)
    before=nav.workspace_snapshot()
    requests=selected_metrics(analysis_bindings(imaging,segmentation,nav,(('seg',1),),'target','oblique_plane'),('region_count','mean','area_mm2','volume_mm3','out_of_coverage_count'))
    service,result=finished(imaging,segmentation,requests,limits=Limits(chunk_positions=2))
    try:
        rows={m.metric_id:m for m in result.metrics}
        assert rows['region_count'].value==6 and rows['region_count'].unit_code=='pixel'
        assert rows['mean'].value==pytest.approx(106.)
        assert rows['area_mm2'].value==pytest.approx(1.5)
        assert rows['volume_mm3'].reason=='not_applicable_to_scope'
        assert nav.workspace_snapshot()==before
        assert nav.state(0).oblique==stack
        assert decode_archive(encode_archive(service.archive))==service.archive
        # Reopened plane uses recorded geometry, not current navigation.
        assert requests_for(result)[0].scope==requests[0].scope
    finally:service.close();drain(service)


def test_spatial_chunk_limit_and_cancellation():
    imaging,segmentation=pair()
    requests=binding(imaging,segmentation,'seg',1,'target')
    captured=OwnerInputs(imaging,segmentation).capture(requests)[0]
    with pytest.raises(CalculationError,match='resource_limit'):
        calculate_binding(captured,None,None,limits=Limits(max_work_bytes=100))
    with pytest.raises(CalculationCancelled):
        calculate_binding(captured,lambda:True,None,limits=Limits())


def test_spatial_extension_tampering_and_old_format_migration():
    imaging,segmentation=pair();service,result=finished(imaging,segmentation,binding(imaging,segmentation,'seg',1,'target'))
    try:
        payload=json.loads(json.dumps(encode_archive(service.archive)))
        result_payload=payload['records'][0]['result']
        sampling = dict(result_payload['spec']['extensions'])['spatial_sampling_v1']
        sampling[0][3][2][0]=100
        with pytest.raises(ValueError):decode_archive(payload)
    finally:service.close();drain(service)


def test_mapped_slice_stack_uses_mask_indices_and_chunk_bound(monkeypatch):
    imaging,segmentation=pair()
    nav=SimpleNamespace(active_cell_id=lambda:None)
    requests=selected_metrics(analysis_bindings(imaging,segmentation,nav,(('seg',1),),'target','native_stack',axis='z',first=0,last=1),('mean','region_count','volume_mm3'))
    sizes=[]; original=ScalarSampler.sample
    def observed(self,start,stop,selected):
        sizes.append(stop-start)
        return original(self,start,stop,selected)
    monkeypatch.setattr(ScalarSampler,'sample',observed)
    service,result=finished(imaging,segmentation,requests,limits=Limits(chunk_positions=2,max_positions=3))
    try:
        means=[m.value for m in result.metrics if m.metric_id=='mean']
        assert means==[106.,103.5,108.5]
        assert max(sizes)<=2
        assert all(sum(h.counts)==h.finite_count for h in result.histograms)
    finally:service.close();drain(service)


def test_mapped_histogram_preview_and_metric_subset_reuse():
    imaging,segmentation=pair()
    requests=selected_metrics(binding(imaging,segmentation,'seg',1,'target'),('mean','region_count'))
    service,result=finished(imaging,segmentation,requests)
    try:
        recorded=requests_for(result)
        subset=tuple(replace(b,volume=replace(b.volume,metrics=(MetricRequest('mean'),))) for b in recorded)
        def forbidden(*args,**kwargs):raise AssertionError('unnecessary numerical calculation')
        service.compute=forbidden
        run=service.submit(subset,USER);drain(service)
        assert service.result(run).finished_at==result.finished_at
        original=service.result(run)
        changed=tuple(replace(b,histogram=replace(b.histogram,bin_count=5)) for b in requests_for(original))
        preview=service.submit(changed,USER,preview_of=original.run_id);drain(service)
        assert service.status(preview).state=='succeeded',service.status(preview)
        assert len(service.result(preview).histograms[0].counts)==5
        applied=service.apply_histogram_preview(preview,original.run_id,USER)
        assert applied.histograms[0].finite_count==12
    finally:service.close();drain(service)


def test_mapped_saved_roi_uses_original_plane_and_selected_source():
    imaging,segmentation=pair()
    from piriview.measurements.models import RoiAnnotation,MeasurementView,MeasurementDisplay
    from piriview.measurements.recall import geometry_for_view
    from piriview.measurements.service import MeasurementService
    from piriview.measurements.roi import rasterize
    view=MeasurementView('axial',0,display=MeasurementDisplay())
    plane=geometry_for_view(imaging.loaded_dataset('image'),view)
    points=tuple(plane.geometry.patient_point(r,c) for r,c in ((-.4,-.4),(-.4,2.4),(1.4,2.4),(1.4,-.4)))
    item=RoiAnnotation('roi','image','Saved ROI',plane,points,view=view)
    measurements=MeasurementService(USER);measurements.restore((item,))
    requests=selected_metrics(measurement_binding(imaging,measurements,'roi','target'),('mean','area_mm2','volume_mm3'))
    service=StatisticsService(OwnerInputs(imaging,segmentation,measurements));service.DEBOUNCE_SECONDS=0
    try:
        run=service.submit(requests,USER);drain(service)
        assert service.status(run).state=='succeeded',service.status(run)
        result=service.result(run);rows={m.metric_id:m for m in result.metrics}
        assert rows['mean'].value==103.5 and rows['area_mm2'].value==6
        assert rows['volume_mm3'].reason=='not_applicable_to_scope'
        assert decode_archive(encode_archive(service.archive))==service.archive
        assert verify_archive(service.archive,service.inputs)==((run,'current'),)
        slab=replace(item,view=replace(view,display=MeasurementDisplay(slab_mode='MIP')))
        measurements.restore((slab,))
        with pytest.raises(ValueError,match='single-plane'):
            measurement_binding(imaging,measurements,'roi','target')
    finally:service.close();drain(service)


def test_mapped_large_integer_values_leave_geometry_available():
    imaging,segmentation=pair();target=imaging.loaded_dataset('target')
    raw=np.full(target.shape,2**53+1,np.uint64)
    target=LoadedImageDataset('target','PT','Target',raw,frame_geometries=target.frame_geometries)
    imaging=ImagingService.from_workspace(ImagingWorkspace(imaging.series(),(imaging.loaded_dataset('image'),target),()))
    service,result=finished(imaging,segmentation,binding(imaging,segmentation,'seg',1,'target'))
    try:
        rows={m.metric_id:m for m in result.metrics}
        assert rows['volume_mm3'].value==12
        assert rows['mean'].reason=='numeric_precision_unsupported'
        assert result.histograms[0].reason=='numeric_precision_unsupported'
    finally:service.close();drain(service)


def test_actual_csv_and_xlsx_include_transform_and_coverage(tmp_path):
    import zipfile,csv,io
    from piriview.quantification.exporting import export_csv_package,export_xlsx
    imaging,segmentation=pair();service,result=finished(imaging,segmentation,binding(imaging,segmentation,'seg',1,'target'))
    try:
        for fn,name in ((export_csv_package,'spatial.zip'),(export_xlsx,'spatial.xlsx')):
            fn(result,tmp_path/name,USER)
            with zipfile.ZipFile(tmp_path/name) as archive:
                content=b'\n'.join(archive.read(n) for n in archive.namelist())
                assert b'spatial_sampling' in content and b'linear_float64_v1' in content
    finally:service.close();drain(service)


def test_rotated_relationship_uses_forward_anchor_to_source_mapping():
    imaging,segmentation=pair()
    forward=RigidTransform((0.,-1.,0.,1.,0.,0.,0.,0.,1.),(1.,0.,0.))
    imaging.set_pair_alignment('image','target',forward.inverse(),catalog_revision=imaging.catalog_revision,alignment_revision=imaging.alignment_revision)
    requests=binding(imaging,segmentation,'seg',1,'target')
    service,result=finished(imaging,segmentation,requests)
    try:
        rows={m.metric_id:m for m in result.metrics}
        assert requests[0].spatial.transform==forward
        assert rows['mean'].value==pytest.approx(106.5)
        assert rows['out_of_coverage_count'].value==0
    finally:service.close();drain(service)


def test_format28_migration_preserves_original_result_digests():
    from piriview.project import ProjectDocument
    from piriview.project.codec import to_manifest
    from piriview.project.migrations import migrate_project_dict
    imaging,segmentation=pair();service,result=finished(imaging,segmentation,binding(imaging,segmentation,'seg',1,'image'))
    try:
        payload=json.loads(json.dumps(to_manifest(replace(ProjectDocument(),analyses=service.archive))))
        payload['project_format_version']=28;payload['analyses']['schema_version']='3.0'
        migrated=migrate_project_dict(payload)
        assert payload['project_format_version']==28
        restored=decode_archive(migrated['analyses'])
        assert restored.records[0].result.result_digest==result.result_digest
        assert migrated['project_format_version']==46
    finally:service.close();drain(service)
