"""Real cropped native-grid Fusion packages and physical Nav2 regressions."""
from dataclasses import replace
from threading import Event
import json
import zipfile

import nibabel as nib
import numpy as np
import pytest

from piriview.core.cancellation import ComputationCancelled
from piriview.imaging.masked_volume import affine, capture, prepare, staged_workspace, publish
from piriview.imaging.masked_results import masked_groups
from piriview.imaging.geometry import VolumeGeometry
from piriview.imaging.synchronization import match_parallel_slice, SliceMatchReason as Reason
from piriview.imaging.transforms import RigidTransform
from piriview.imaging.relationships import CoordinateLink
from piriview.imaging.workspace import ImagingWorkspace
from piriview.imaging.service import ImagingService
from piriview.fusion.workspace import FusionWorkspace
from piriview.project.masked_export import capture_masked_package, export_masked_package
from test_mask_volume_correction import clinical_scene
from test_file_import import controller, open_images, write_nifti
from test_project import save, reload_into


def masked_fusion(tmp_path, owner=None):
    c, base, original = clinical_scene(tmp_path, owner=owner)
    matrix = affine(base); matrix[:3,:3] *= .5; matrix[:3,3] += (5.,-3.,2.)
    data = np.linspace(0.,.06,18*24*32,dtype=np.float32).reshape(18,24,32)
    # Overlay has only the left region. Its cropped in-plane centre differs from
    # the broad CT crop, while their finite physical slice fields still overlap.
    data[:,:,16:] = np.nan
    data[4,8,8] = 0.  # genuine zero inside selected anatomy
    d = open_images(c,[write_nifti(tmp_path/'iodine.nii',data.transpose(2,1,0),
        np.diag([-1.,-1.,1.,1.])@matrix)]).descriptors[0]
    overlay = c.imaging.loaded_dataset(d.dataset_id)
    workspace = c.imaging.workspace_snapshot()
    link = CoordinateLink(base.dataset_id,overlay.dataset_id,base.mpr_geometry.frame_of_reference_uid,
        overlay.mpr_geometry.frame_of_reference_uid,RigidTransform(translation=(5.,-3.,2.)))
    c.imaging.adopt_workspace(ImagingService.from_workspace(ImagingWorkspace(workspace.descriptors,workspace.datasets,(link,))))
    fusion = FusionWorkspace(c.imaging); fusion.select_sources(base.dataset_id,overlay.dataset_id)
    recipe = fusion.commit(description='CT iodine',confirmed=True)
    request = capture(c.imaging,c.segmentation,recipe.dataset_id,original.segmentation_id,(1,2),'Lungs — Masked Fusion',True)
    stage = staged_workspace(request,prepare(request,tmp_path/'result',Event()))
    publish(c.imaging,c.segmentation,request,stage)
    return c,stage.imaging.series()[-1],stage.segmentation,base,overlay


def test_cropped_native_physical_matching_nav2_aliases_and_restore(tmp_path):
    c,fusion,mask,base,overlay = masked_fusion(tmp_path)
    a,b,f = fusion.base_dataset_id,fusion.overlay_dataset_id,fusion.dataset_id
    assert len(masked_groups(c.imaging))==1
    source,target = c.imaging.loaded_dataset(a),c.imaging.loaded_dataset(b)
    assert source.shape != target.shape
    point = source.mpr_geometry.patient_point(1,(source.shape[1]-1)/2,(source.shape[2]-1)/2)
    mapped = c.imaging.coordinate_transform(a,b).point(point)
    coordinates = target.mpr_geometry.voxel_coordinates(mapped)
    assert any(x > n-.5 or x < -.5 for x,n in zip(coordinates[1:],target.shape[1:]))
    for first,second in ((a,b),(f,b),(b,a),(b,f),(a,f),(f,a)):
        index=1 if first in (a,f) else 3
        match=c.imaging.cross_series_slice_match(first,'axial',index,second,'axial')
        assert match.reason==Reason.MATCHED
        assert match.slice_index==(3 if second==b else 1)
    assert c.imaging.cross_series_slice_match(a,'axial',6,b,'axial').reason==Reason.OUTSIDE_PLANE_COVERAGE
    for cell,identity in enumerate((a,b,f)):
        c.assign_series_to_cell(identity,cell_id=cell)
        c.set_slice(cell,0)
        c.set_scroll_sync_member(cell,True)
    original_states=[c.navigation.state(i).snapshot() for i in range(3)]
    c.set_slice(0,1) # explicit enable is still required
    assert c.navigation.state(1).slice_index==0
    c.set_scroll_sync_enabled(True)
    c.set_slice(0,1)
    assert [c.navigation.state(i).slice_index for i in range(3)]==[1,3,1]
    assert c.scroll_sync_links(0)[0].target.dataset_id==b
    c.set_slice(1,1)
    assert [c.navigation.state(i).slice_index for i in range(3)]==[0,1,0]
    for i,state in enumerate(original_states):
        after=c.navigation.state(i).snapshot()
        for key in ('window_center','window_width','zoom','pan','fusion_opacity'):
            if key in state:assert state[key]==after[key]
    before=c.navigation.state(1).slice_index
    c.set_slice(0,6)
    assert c.navigation.state(1).slice_index==before # no unrelated edge clamp
    c.set_scroll_sync_member(1,False)
    c.set_slice(0,1)
    assert c.navigation.state(1).slice_index==before
    save(c,tmp_path/'saved.piriview')
    fresh=controller();reload_into(fresh,tmp_path/'saved.piriview')
    assert masked_groups(fresh.imaging)==masked_groups(c.imaging)
    assert fresh.navigation.scroll_sync()==c.navigation.scroll_sync()
    assert fresh.imaging.cross_series_slice_match(b,'axial',3,f,'axial').slice_index==1
    assert capture_masked_package(fresh.imaging,fresh.segmentation,f).segmentation.segmentation_id==mask.segmentation_id
    # Similar, same-frame CT sources outside a committed pair remain unsupported.
    assert c.imaging.cross_series_slice_match(base.dataset_id,'axial',1,a,'axial').reason==Reason.UNSUPPORTED_PAIR
    w=c.imaging.workspace_snapshot()
    # Removing approval on different frames cannot inherit permission from recipe.
    with pytest.raises(ValueError,match='alignment is missing'):
        ImagingService.from_workspace(ImagingWorkspace(w.descriptors,w.datasets,()))
    # A noncommitted draft with identical geometry and an approved transform
    # grants no cross-series scroll permission.
    numerical=tuple(d for d in w.descriptors if d.modality!='FUSION')
    uncommitted=ImagingService.from_workspace(ImagingWorkspace(numerical,w.datasets,w.links))
    assert not uncommitted.approved_fusion_pair(a,b)
    assert uncommitted.cross_series_slice_match(a,'axial',1,b,'axial').reason==Reason.UNSUPPORTED_PAIR


@pytest.mark.parametrize('angle',[0.,.37])
@pytest.mark.parametrize('reverse',[False,True])
def test_plane_overlap_anisotropy_obliquity_reversal_and_disjoint(angle,reverse):
    rotation=RigidTransform.from_controls(angles=(0,np.rad2deg(angle),0))
    def vec(v):return tuple(np.asarray(rotation.rotation).reshape(3,3)@v)
    a=VolumeGeometry((0,0,0),vec((0,0,2)),vec((0,1.2,0)),vec((.7,0,0)),'frame')
    origin=a.patient_point(1,0,2)
    step=vec((0,0,-1 if reverse else 1))
    if reverse:origin=tuple(np.asarray(origin)+np.asarray(vec((0,0,4))))
    b=VolumeGeometry(origin,step,vec((0,1.2,0)),vec((.7,0,0)),'frame')
    def match(index, target=b, **kw):
        return match_parallel_slice(a,(8,10,20),0,index,target,(5,10,3),0,plane_overlap=True,**kw)
    assert match(2).slice_index==2
    assert match(0).reason==Reason.OUTSIDE_PLANE_COVERAGE
    # Centre check rejects this; finite footprints overlap.
    assert match_parallel_slice(a,(8,10,20),0,2,b,(5,10,3),0).reason==Reason.OUTSIDE_COVERAGE
    disjoint=replace(b,origin=tuple(np.asarray(b.origin)+np.asarray(vec((40,0,0)))))
    assert match(2,disjoint).reason==Reason.OUTSIDE_PLANE_COVERAGE
    nonparallel=replace(b,row_step=vec((0,1.2,.3)))
    assert match(2,nonparallel).reason==Reason.NONPARALLEL
    # Display rectangle may overlap while its underlying native volume does not.
    assert match(2,source_coverage=(disjoint,(5,10,3))).reason==Reason.OUTSIDE_PLANE_COVERAGE


@pytest.mark.parametrize('advanced,validity,unpacked',[(False,False,False),(True,False,False),(True,True,False),(True,True,True)])
def test_packages_current_copy_exact_numeric_validity_and_reopen(tmp_path,advanced,validity,unpacked):
    c,f,mask,base,overlay=masked_fusion(tmp_path)
    before=[(s,s.volume.copy(),affine(s).copy()) for s in (base,overlay)]
    # Edits after creation must be exported, independently of the frozen image mask.
    from test_segment_editing import stroke
    c.segmentation.update_label((mask.segmentation_id,1),name='Edited left')
    c.assign_series_to_cell(f.base_dataset_id,cell_id=0)
    c.segment_tools.select(0,(mask.segmentation_id,1))
    c.set_slice(0,0)
    stroke(c,[(0.,0.)],erase=True)
    changed=c.segmentation.get(mask.segmentation_id).values.copy()
    assert not np.array_equal(changed,mask.values)
    save(c,tmp_path/'saved.piriview')
    fresh=controller();reload_into(fresh,tmp_path/'saved.piriview')
    snapshot=capture_masked_package(fresh.imaging,fresh.segmentation,f.dataset_id)
    assert snapshot.segmentation.labels[0].name=='Edited left'
    output=tmp_path/('package' if unpacked else 'package.zip')
    export_masked_package(snapshot,output,Event(),advanced=advanced,validity=validity,unpacked=unpacked)
    folder=output
    if not unpacked:
        folder=tmp_path/'extracted';folder.mkdir()
        with zipfile.ZipFile(output) as archive:archive.extractall(folder)
    names={p.name for p in folder.iterdir()}
    required={'CT.nii.gz','Overlay.nii.gz','Segmentation.nii.gz','manifest.json'}
    assert required <= names
    if not advanced:assert names==required
    manifest=json.loads((folder/'manifest.json').read_text(encoding='utf-8'))
    assert manifest['segmentation']['state']=='current snapshot'
    assert manifest['segmentation']['labels'][0]['name']=='Edited left'
    assert manifest['mask_applied']['creation_segmentation_id']==mask.segmentation_id
    assert manifest['fusion']['recipe']['dataset_id']==f.dataset_id
    assert 'NaN' in manifest['validity']
    assert manifest['segmentation']['name']==mask.name
    if advanced:
        assert {a['target_dataset_id'] for a in manifest['segmentation']['image_associations']}=={f.base_dataset_id,f.overlay_dataset_id}
    assert manifest['fusion']['overlay_to_base']['translation']!=[0,0,0]
    for i,name in enumerate(('CT','Overlay')):
        expected=snapshot.images[i]
        assert manifest['images'][i]['semantics']==json.loads(json.dumps(expected.metadata['semantics']))
        image=nib.load(folder/(name+'.nii.gz'))
        data=np.asanyarray(image.dataobj).transpose(2,1,0)
        np.testing.assert_array_equal(data,expected.values)
        np.testing.assert_allclose(image.affine,np.diag([-1.,-1.,1.,1.])@expected.affine,rtol=0,atol=1e-12)
        assert (name+'-validity.nii.gz' in names)==validity
        if validity:np.testing.assert_array_equal(np.asarray(nib.load(folder/(name+'-validity.nii.gz')).dataobj).transpose(2,1,0),np.isfinite(data))
    assert np.any(snapshot.images[1].values==0)
    np.testing.assert_array_equal(np.asarray(nib.load(folder/'Segmentation.nii.gz').dataobj).transpose(2,1,0),changed)
    for source,values,matrix in before:
        assert c.imaging.loaded_dataset(source.dataset_id) is source
        np.testing.assert_array_equal(source.volume,values);np.testing.assert_array_equal(affine(source),matrix)
    assert (tmp_path/'result/layer_0_validity.nii.gz').is_file()


@pytest.mark.parametrize('failure',['cancel-before','cancel-writing','io','collision'])
def test_atomic_export_cancellation_errors_and_existing_output(tmp_path,monkeypatch,failure):
    import piriview.project.masked_export as module
    c,f,*_=masked_fusion(tmp_path)
    snapshot=capture_masked_package(c.imaging,c.segmentation,f.dataset_id)
    destination=tmp_path/'output.zip';cancel=Event()
    if failure=='cancel-before':cancel.set()
    if failure=='collision':destination.write_bytes(b'keep existing')
    if failure=='io':
        monkeypatch.setattr(module,'export_labelmap',lambda *a:(_ for _ in ()).throw(OSError('injected IO error')))
    def progress(*args):
        if failure=='cancel-writing':cancel.set()
    with pytest.raises((ValueError,OSError,ComputationCancelled)):
        export_masked_package(snapshot,destination,cancel,progress=progress)
    assert destination.exists()==(failure=='collision')
    if destination.exists():assert destination.read_bytes()==b'keep existing'
    assert not list(tmp_path.glob('.piriview-package-*'))


def test_scalar_export_and_explicit_creation_fallback(tmp_path):
    from test_mask_volume_correction import create
    c,source,mask=clinical_scene(tmp_path)
    derived=create(c,source,mask,tmp_path,True)
    snapshot=capture_masked_package(c.imaging,c.segmentation,derived.dataset_id)
    snapshot=replace(snapshot,segmentation=None)
    export_masked_package(snapshot,tmp_path/'scalar.zip',Event())
    with zipfile.ZipFile(tmp_path/'scalar.zip') as archive:
        assert set(archive.namelist())=={'Image.nii.gz','Segmentation.nii.gz','manifest.json'}
        assert json.loads(archive.read('manifest.json'))['segmentation']['state']=='original creation snapshot'


def test_approved_rigid_rotation_and_explicit_oblique_fusion_alias(tmp_path):
    from piriview.core.oblique import ObliqueStack
    c,f,*_=masked_fusion(tmp_path)
    a,b=f.base_dataset_id,f.overlay_dataset_id
    # Parallel display stacks with different counts/steps/origins: their physical
    # centres match even though the absolute display indices differ.
    source=ObliqueStack((-4,-4,2),(1,0,0),(0,1,0),(20,20),.5,1.,0.,7)
    mapping=c.imaging.coordinate_transform(a,b)
    target=replace(source,anchor=mapping.point(source.anchor),step_mm=.5,count=13)
    match=c.imaging.cross_series_slice_match(a,'oblique',1,b,'oblique',source,target)
    assert match.reason==Reason.MATCHED and match.slice_index==2
    assert c.imaging.cross_series_slice_match(f.dataset_id,'oblique',1,a,'oblique',source,source).slice_index==1
    outside=replace(target,anchor=(500,500,500))
    assert c.imaging.cross_series_slice_match(a,'oblique',1,b,'oblique',source,outside).reason==Reason.OUTSIDE_PLANE_COVERAGE
    tilted=replace(target,column=(0.,0.,1.))
    assert c.imaging.cross_series_slice_match(a,'oblique',1,b,'oblique',source,tilted).reason==Reason.NONPARALLEL
    # A reviewed 3D rotation must rotate both normal and footprint, not permit
    # arbitrary native planes merely because an alignment exists.
    transform=RigidTransform.from_controls((3,-2,4),(17,11,9))
    rotation=np.asarray(transform.rotation).reshape(3,3)
    geometry=VolumeGeometry((0,0,0),(0,0,2),(0,1,0),(.7,0,0),'first')
    shifted=VolumeGeometry(transform.point((0,0,0)),tuple(rotation@geometry.slice_step),
        tuple(rotation@geometry.row_step),tuple(rotation@geometry.column_step),'second')
    link=CoordinateLink('a','b','first','second',transform)
    # CoordinateLink stores first->second.
    result=match_parallel_slice(geometry,(8,10,20),0,3,shifted,(8,10,20),0,
        source_dataset_id='a',target_dataset_id='b',coordinate_link=link,plane_overlap=True)
    assert result.reason==Reason.MATCHED and result.slice_index==3
    rejected=match_parallel_slice(geometry,(8,10,20),0,3,shifted,(8,10,20),0,
        source_dataset_id='a',target_dataset_id='b',plane_overlap=True)
    assert rejected.reason==Reason.DIFFERENT_FRAME


def test_saved_result_groups_and_exports_in_fresh_qt_process(tmp_path):
    import os
    from pathlib import Path
    import subprocess
    import sys
    from piriview.core.workspace import WorkspacePresentation
    c,f,*_=masked_fusion(tmp_path)
    path=tmp_path/'restart.piriview'
    save(c,path,WorkspacePresentation(selected_series_id=f.dataset_id))
    code='''
import sys
from threading import Event
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QThreadPool
from piriview.ui.main_window import MainWindow
from piriview.imaging.masked_results import masked_groups
from piriview.project.masked_export import capture_masked_package,export_masked_package
from test_project import reload_into
app=QApplication([])
window=MainWindow()
reload_into(window.controller,sys.argv[1])
window.show()
app.processEvents()
identity=window.series_list.selected_dataset_id()
assert identity==sys.argv[2]
assert len(masked_groups(window.imaging))==1
snapshot=capture_masked_package(window.imaging,window.controller.segmentation,identity)
export_masked_package(snapshot,sys.argv[3],Event())
window.close()
QThreadPool.globalInstance().waitForDone()
app.processEvents()
'''
    root=Path(__file__).resolve().parents[1]
    env=dict(os.environ,QT_QPA_PLATFORM='offscreen',PYTHONPATH=os.pathsep.join((str(root/'src'),str(root/'tests'))))
    result=subprocess.run([sys.executable,'-c',code,str(path),f.dataset_id,str(tmp_path/'restart.zip')],
        env=env,capture_output=True,text=True,timeout=45)
    assert result.returncode==0,result.stdout+result.stderr
    with zipfile.ZipFile(tmp_path/'restart.zip') as package:
        assert set(package.namelist())=={'CT.nii.gz','Overlay.nii.gz','Segmentation.nii.gz','manifest.json'}
