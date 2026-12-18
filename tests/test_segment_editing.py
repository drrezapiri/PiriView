"""Physical-grid, transaction, lock, Elements and project regression cases."""
from piriview.project.migrations import CURRENT_PROJECT_FORMAT_VERSION
from dataclasses import replace
import numpy as np
import pytest
from piriview.core.slab import SlabMode, SlabSettings
from piriview.core.workspace import WorkspacePresentation
from piriview.imaging.geometry import PlaneGeometry
from piriview.imaging.file_loader import load_file
from piriview.imaging.mpr import extract_plane
from piriview.segmentation.service import SegmentationService
from piriview.segmentation.models import LabelMap, SegmentAssociation, SegmentLabel
from piriview.project import ProjectSerializer
from test_file_import import controller, open_images, write_nifti
from test_project import reload_into, rewrite_archive, save


@pytest.fixture
def editing_controller(tmp_path):
    c = controller()
    p = write_nifti(tmp_path/'image.nii', np.arange(9*10*11, dtype=np.int16).reshape(9,10,11), np.diag([-1.,-2.,3.,1.]))
    prepared = open_images(c, [p])
    identity = prepared.descriptors[0].dataset_id
    for cell in (0, 1):
        c.assign_series_to_cell(identity, cell_id=cell)
    c.select_cell(0)
    c.segment_tools.new(0, 'First')
    return c


def stroke(c, points, *, radius=.51, erase=False, cell=0, threshold=None):
    c.segment_tools.gesture(cell, 'begin', points[0], radius, erase, threshold)
    for point in points[1:]:
        c.segment_tools.gesture(cell, 'move', point, radius, erase, threshold)
    c.segment_tools.gesture(cell, 'finish', points[-1], radius, erase, threshold)


def test_threshold_brush_uses_inclusive_source_values_and_bounded_history(editing_controller):
    c = editing_controller
    _, _, source, dataset = c.segment_tools.source(0)
    target = c.segment_tools.target(0)
    image = extract_plane(dataset, c.navigation.state(0).orientation, c.navigation.state(0).slice_index)
    first, second = float(image.pixels[3, 3]), float(image.pixels[3, 4])
    assert first != second and c.segment_tools.threshold_units(0) == 'intensity'

    stroke(c, [(3., 3.), (3., 4.)], threshold=(first, first))
    plane = c.viewport_frame(0).label_planes[0].values
    assert plane[3, 3] == c.segmentation.selected[1] and plane[3, 4] == 0
    committed = c.segmentation.maps()[0].values.copy()
    c.segmentation.history()
    assert not c.segmentation.maps()[0].values.any()
    c.segmentation.history(True)
    np.testing.assert_array_equal(c.segmentation.maps()[0].values, committed)

    stroke(c, [(3., 3.)], erase=True, threshold=(first, first))
    assert c.viewport_frame(0).label_planes[0].values[3, 3] == 0
    c.segmentation.history()
    np.testing.assert_array_equal(c.segmentation.maps()[0].values, committed)
    with pytest.raises(ValueError, match='Minimum threshold'):
        stroke(c, [(3., 3.)], threshold=(second, first))
    assert c.segmentation.stroke is None


def test_elements_move_requires_all_label_view_and_no_live_stroke(editing_controller):
    c = editing_controller
    stroke(c, [(3., 3.)])
    snapshot = c.segmentation.calculate_elements()
    c.segment_tools.gesture(0, 'begin', (4., 4.), .51, False)
    with pytest.raises(ValueError, match='stroke'):
        c.segmentation.change_elements(snapshot, (1,), 'Moved')
    c.segmentation.cancel_stroke()
    item, label = c.segmentation.label()
    source = c.segment_tools.source(0)[2]
    c.segmentation.set_associations(item.segmentation_id, (SegmentAssociation(source, (label.value,)),))
    snapshot = c.segmentation.calculate_elements()
    with pytest.raises(ValueError, match='all-label'):
        c.segment_tools.change_elements(0, snapshot, (1,), 'Moved')
    np.testing.assert_array_equal(c.segmentation.get(item.segmentation_id).values, item.values)
    assert len(c.segmentation.get(item.segmentation_id).labels) == 1


def test_export_rejects_uncommitted_stroke(editing_controller, tmp_path):
    c = editing_controller
    identity = c.segmentation.selected
    c.segment_tools.gesture(0, 'begin', (4., 4.), .51, False)
    with pytest.raises(ValueError, match='Finish or cancel'):
        c.segment_tools.export(identity, tmp_path/'mask.nrrd')
    assert not (tmp_path/'mask.nrrd').exists()
    c.segmentation.cancel_stroke()


@pytest.mark.parametrize('orientation', ['axial', 'coronal', 'sagittal'])
def test_stroke_hits_original_voxel_in_every_native_plane(editing_controller, orientation):
    c = editing_controller
    c.set_orientation(0, orientation); c.set_slice(0, 3)
    target = c.segment_tools.target(0)
    mask, label = c.segmentation.label()
    original = mask.values.copy()
    source = c.imaging.loaded_dataset(target.source_id).volume.copy()
    point = (2., 4.)
    physical = target.source_plane.patient_point(*point)
    xyz = np.rint(np.linalg.solve(mask.affine[:3,:3], np.array(physical)-mask.affine[:3,3])).astype(int)
    nav = c.navigation.snapshot()
    stroke(c, [point])
    result = c.segmentation.get(mask.segmentation_id).values
    assert np.count_nonzero(result) == 1
    assert result[tuple(xyz[::-1])] == label.value
    assert c.navigation.snapshot() == nav
    np.testing.assert_array_equal(c.imaging.loaded_dataset(target.source_id).volume, source)
    np.testing.assert_array_equal(mask.values, original)
    assert not result.flags.writeable
    c.segmentation.history(); np.testing.assert_array_equal(c.segmentation.get(mask.segmentation_id).values, original)
    c.segmentation.history(True); np.testing.assert_array_equal(c.segmentation.get(mask.segmentation_id).values, result)


def test_sparse_line_physical_diameter_and_cancel(editing_controller):
    c = editing_controller; mask, _ = c.segmentation.label()
    c.segment_tools.gesture(0, 'begin', (3.,1.), 2.01, False)
    c.segment_tools.gesture(0, 'move', (3.,7.), 2.01, False)
    assert not mask.values.any() and not c.segmentation.get(mask.segmentation_id).values.any()
    assert c.viewport_frame(0).label_planes[0].values.any()
    with pytest.raises(ValueError, match='stroke'):
        c.capture_project(WorkspacePresentation())
    c.segment_tools.gesture(0, 'finish', (3.,7.), 2.01, False)
    plane = c.viewport_frame(0).label_planes[0].values
    assert np.all(plane[3, 1:8]) and np.all(plane[2, 1:8]) and not plane[1].any()
    prior = c.segmentation.get(mask.segmentation_id).values
    c.segment_tools.gesture(0, 'begin', (6.,4.), 1, False)
    c.set_slice(0, 2)
    assert c.segmentation.stroke is None
    assert c.segmentation.get(mask.segmentation_id).values is prior


def test_break_in_pointer_path_does_not_paint_across_outside(editing_controller):
    c = editing_controller
    c.segment_tools.gesture(0, 'begin', (3.,1.), .51, False)
    c.segment_tools.gesture(0, 'move', None, .51, False)
    c.segment_tools.gesture(0, 'finish', (3.,7.), .51, False)
    plane=c.viewport_frame(0).label_planes[0].values
    assert plane[3,1] and plane[3,7] and not plane[3,2:7].any()


def test_locks_visibility_overwrite_and_active_only_eraser(editing_controller):
    c=editing_controller; s=c.segmentation; first=s.selected
    stroke(c, [(3.,3.)])
    s.update_label(first, locked=True, visible=False)
    assert 'Show and unlock' in c.segment_tools.reason(0)
    with pytest.raises(ValueError, match='unlock'):
        stroke(c, [(3.,3.)])
    with pytest.raises(ValueError, match='Unlock'):
        s.delete_segment(first)
    second=c.segment_tools.new(0, 'Second', first[0])
    stroke(c, [(3.,2.),(3.,4.)], radius=1.1)
    plane=c.viewport_frame(0).label_planes[0].values
    assert plane[3,3]==first[1] and plane[3,2]==second[1]
    stroke(c, [(3.,2.),(3.,4.)], radius=1.1, erase=True)
    plane=c.viewport_frame(0).label_planes[0].values
    assert plane[3,3]==first[1] and plane[3,2]==0
    s.update_label(first, locked=False)
    stroke(c, [(3.,3.)])
    assert c.viewport_frame(0).label_planes[0].values[3,3]==second[1]


def test_other_labelmap_locked_region_blocks_additive_paint(editing_controller):
    c=editing_controller; s=c.segmentation; first=s.selected
    stroke(c, [(3.,3.)]); s.update_label(first, locked=True)
    c.segment_tools.new(0,'Other mask')
    stroke(c, [(3.,2.),(3.,4.)], radius=1.1)
    planes=c.viewport_frame(0).label_planes
    assert planes[0].values[3,3] and planes[1].values[3,2] and not planes[1].values[3,3]


def test_invalid_grid_slab_and_stale_cell_never_commit(editing_controller):
    c=editing_controller; item,_=c.segmentation.label()
    c.set_slab(0, SlabSettings(SlabMode.MIP,9))
    with pytest.raises(ValueError, match='Slab Off'):
        stroke(c, [(3.,3.)])
    c.set_slab(0, SlabSettings())
    c.segment_tools.gesture(0,'begin',(3.,3.),1,False)
    c.select_cell(1)
    assert c.segmentation.stroke is None and not c.segmentation.get(item.segmentation_id).values.any()
    c.select_cell(0)
    from piriview.segmentation.editing import native_slice
    with pytest.raises(ValueError, match='between'):
        native_slice(item, PlaneGeometry((0,0,.1),(0,2,0),(1,0,0)))
    with pytest.raises(ValueError, match='aligned'):
        native_slice(item, PlaneGeometry((0,0,0),(1,1,1),(1,-1,0)))


def test_noop_history_and_failed_oversized_commit_are_atomic(editing_controller):
    c=editing_controller;s=c.segmentation
    stroke(c, [(3.,3.)]); expected=s.maps()[0].values
    stroke(c, [(3.,3.)])
    s.history(); assert not s.maps()[0].values.any()
    s.history(True); np.testing.assert_array_equal(s.maps()[0].values,expected)
    expected=s.maps()[0].values
    s.HISTORY_BYTES=1
    c.segment_tools.gesture(0,'begin',(4.,4.),1,False)
    assert c.viewport_frame(0).label_planes[0].values[4,4]
    with pytest.raises(ValueError, match='undo budget'):
        c.segment_tools.gesture(0,'finish',(4.,4.),1,False)
    assert not c.viewport_frame(0).label_planes[0].values[4,4]
    assert s.maps()[0].values is expected


def test_creation_properties_delete_and_history_keep_label_identity(editing_controller):
    c=editing_controller;s=c.segmentation;first=s.selected
    second=c.segment_tools.new(0,'Empty second',first[0])
    s.update_label(second,name='Renamed',color=(20,40,60),locked=True,visible=False)
    assert s.label()[1] == SegmentLabel(second[1], 'Renamed', (20, 40, 60), False, True,
                                            created_by=s.label()[1].created_by, origin='manual',
                                            last_edited_by=s.label()[1].last_edited_by)
    s.history(); assert s.label()[1].name=='Empty second'
    s.delete_segment(second); assert s.selected is None
    s.history(); assert s.selected==second
    s.history(); assert s.selected==first
    assert [x.value for x in s.maps()[0].labels]==[first[1]]


def element_service():
    s=SegmentationService()
    values=np.zeros((5,6,7),np.int64)
    values[1,1,1]=7;values[2,2,2]=7;values[3,3,3:5]=7
    item=LabelMap('seg:e','','Elements',values,np.diag([2.,3.,4.,1.]),'image',
                  (SegmentLabel(7,'Region',(40,60,80)),),'Reference')
    s.commit((item,),replace_workspace=True);s.select(('seg:e',7))
    return s


def test_elements_are_six_connected_physical_and_atomic_moves():
    s=element_service();before=s.maps()[0];snap=s.calculate_elements()
    assert [e.voxels for e in snap.elements]==[2,1,1]
    assert sum(e.volume_ml for e in snap.elements)==pytest.approx(4*24/1000)
    assert snap.elements[0].centre==pytest.approx((7,9,12))
    s.set_highlight(snap,(snap.elements[0].value,))
    assert s.maps()[0] is before and s.revision==snap.revision
    s.change_elements(snap,(snap.elements[0].value,), 'Moved')
    moved=s.selected
    assert len(s.maps())==1 and np.count_nonzero(s.maps()[0].values==7)==2
    assert np.count_nonzero(s.maps()[0].values==moved[1])==2
    s.history(); np.testing.assert_array_equal(s.maps()[0].values,before.values)
    assert s.maps()[0].labels==before.labels
    s.history(True);assert s.selected==moved
    fresh=s.calculate_elements();s.change_elements(fresh,(fresh.elements[0].value,))
    assert np.count_nonzero(s.maps()[0].values==moved[1])==0
    s.history();assert np.count_nonzero(s.maps()[0].values==moved[1])==2


def test_elements_reject_stale_review_and_locked_changes():
    s=element_service();snapshot=s.calculate_elements();s.update_label(s.selected,locked=True)
    with pytest.raises(ValueError,match='refresh'):
        s.change_elements(snapshot,(snapshot.elements[0].value,))
    snapshot=s.calculate_elements()
    with pytest.raises(ValueError,match='Unlock'):
        s.change_elements(snapshot,(snapshot.elements[0].value,))


def test_edited_and_empty_segments_locks_selection_roundtrip(editing_controller,tmp_path):
    c=editing_controller;s=c.segmentation;first=s.selected
    stroke(c,[(3.,3.),(3.,6.)],radius=1.5)
    second=c.segment_tools.new(0,'Empty',first[0])
    s.update_label(first,name='Locked region',color=(15,30,60),locked=True,visible=False)
    path=tmp_path/'edited.piriview';document,resolver=save(c,path)
    assert document.project_format_version == CURRENT_PROJECT_FORMAT_VERSION and document.segment_selection==second
    restored=controller();reload_into(restored,path,document,resolver)
    actual=restored.segmentation
    assert actual.selected==second and not actual.can_undo and not actual.can_redo
    assert actual.maps()[0].labels==s.maps()[0].labels
    np.testing.assert_array_equal(actual.maps()[0].values,s.maps()[0].values)
    assert not actual.maps()[0].values.flags.writeable


@pytest.mark.parametrize('version',range(2,10))
def test_legacy_projects_default_unlocked_without_rewriting_sources(editing_controller,tmp_path,version):
    c=editing_controller;stroke(c,[(3.,3.)]);path=tmp_path/'legacy.piriview';save(c,path)
    def legacy(m):
        m['project_format_version']=version;m.pop('segment_selection')
        m.pop('three_d_scene')
        for mask in m['masks']:
            for label in mask['labels']:
                label.pop('locked')
                label.pop('key_contours')
    rewrite_archive(path,legacy);before=path.read_bytes()
    document=ProjectSerializer.load(path)
    assert document.project_format_version == CURRENT_PROJECT_FORMAT_VERSION and document.segment_selection is None
    assert not document.masks[0].labels[0].locked
    assert path.read_bytes()==before


@pytest.mark.parametrize('damage',['lock','selection','unknown_value'])
def test_invalid_project_label_state_rejected(editing_controller,tmp_path,damage):
    c=editing_controller;stroke(c,[(3.,3.)]);path=tmp_path/'bad.piriview';save(c,path)
    def edit(m):
        if damage=='lock':m['masks'][0]['labels'][0]['locked']='false'
        elif damage=='selection':m['segment_selection']=['missing',1]
        else:m['masks'][0]['labels']=[]
    rewrite_archive(path,edit)
    with pytest.raises(ValueError):ProjectSerializer.load(path)


def test_shared_pet_and_fusion_edits_update_one_original_mask(tmp_path):
    from test_segment_associations import setup_pair
    c,ids,_,_,prepared=setup_pair(tmp_path)
    c.commit_import(prepared)
    selection=c.segment_tools.new(0,'Shared edit')
    c.segmentation.set_associations(selection[0],(SegmentAssociation(ids[0]),SegmentAssociation(ids[1])))
    fusion=c.imaging.add_fusion(*ids,description='Editing fusion',window_center=50,window_width=400,pet_display=c.navigation.pet_display(1))
    c.assign_series_to_cell(fusion.dataset_id,cell_id=2)
    c.select_cell(1);c.set_slice(1,2)
    assert c.segment_tools.threshold_units(0)=='HU' and c.segment_tools.threshold_units(1)=='intensity'
    pet = c.imaging.loaded_dataset(ids[1])
    value = float(extract_plane(pet, c.navigation.state(1).orientation, 2).pixels[2,2])
    stroke(c,[(2.,2.)],cell=1,radius=.51,threshold=(value,value))
    mask=c.segmentation.get(selection[0])
    assert mask.values[4,4,4]==selection[1] and np.count_nonzero(mask.values)==1
    c.select_cell(2);c.set_slice(2,4)
    assert c.viewport_frame(2).label_planes[-1].values[4,4]==selection[1]
    stroke(c,[(4.,5.)],cell=2,radius=.51)
    assert c.segmentation.get(selection[0]).values[4,4,5]==selection[1]
    c.segmentation.history()
    assert c.segmentation.get(selection[0]).values[4,4,4]==selection[1]
    assert not c.segmentation.get(selection[0]).values[4,4,5]


def test_native_mask_editing_and_save_without_original_mask_file(tmp_path):
    from piriview.app.importing import ImportChoice,ImportRole
    c=controller();path=write_nifti(tmp_path/'mask.nii',np.ones((6,7,8),np.int16)*7)
    scan=c.scan_import([path])
    c.commit_import(c.prepare_import(scan,(ImportChoice(scan.candidates[0].key,ImportRole.SEGMENTATION,'',True),),replace_workspace=True))
    item=c.segmentation.maps()[0]
    c.assign_series_to_cell(item.native_view_id,cell_id=0);c.select_cell(0)
    c.segment_tools.select(0,(item.segmentation_id,7))
    stroke(c,[(2.,2.)],erase=True)
    new=c.segment_tools.new(0,'New native label')
    stroke(c,[(3.,3.)])
    values=c.segmentation.get(new[0]).values.copy()
    project=tmp_path/'native.piriview';save(c,project);path.unlink()
    restored=controller();reload_into(restored,project)
    np.testing.assert_array_equal(restored.segmentation.get(new[0]).values,values)


def test_small_integer_storage_widens_without_changing_existing_values():
    s=SegmentationService();pixels=np.arange(128,dtype=np.int8).reshape(1,8,16)
    labels=tuple(SegmentLabel(v,str(v),(20,40,60)) for v in range(1,128))
    item=LabelMap('seg:small','','Small',pixels,np.eye(4),'image',labels,'Reference')
    s.commit((item,),replace_workspace=True)
    selected=s.create_segment('image',pixels.shape,item.affine,'New',map_id=item.segmentation_id)
    assert selected[1]==128 and s.get(item.segmentation_id).values.dtype==np.int64
    s.begin_stroke('native',PlaneGeometry((0,0,0),(0,1,0),(1,0,0)),.51)
    s.extend_stroke((0,0,0));s.finish_stroke()
    assert s.get(item.segmentation_id).values[0,0,0]==128
    np.testing.assert_array_equal(s.get(item.segmentation_id).values.reshape(-1)[1:],pixels.reshape(-1)[1:])


def combination_service(*, overlap=False, second_affine=None, second_target='ct'):
    service = SegmentationService()
    left = np.zeros((3, 4, 5), np.int64); left[1, 1, 1] = 1
    right = np.zeros_like(left); right[1, 1, 1 if overlap else 3] = 1
    affine = np.diag((1., 2., 3., 1.))
    first = LabelMap('seg:left', '/tmp/Left_lung_mask.nii.gz', 'Left_lung_mask.nii.gz', left,
        affine, 'ct', (SegmentLabel(1, 'Label 1', (255, 77, 77)),), 'Reviewed', .45,
        (SegmentAssociation('ct'), SegmentAssociation('pet', (1,))))
    second = LabelMap('seg:right', '/tmp/Right_lung_mask.nii.gz', 'Right_lung_mask.nii.gz', right,
        second_affine if second_affine is not None else affine, second_target,
        (SegmentLabel(1, 'Label 1', (255, 77, 77), False, True),), 'Reviewed', .45,
        (SegmentAssociation(second_target),))
    service.commit((first, second), replace_workspace=True)
    service.select(('seg:left', 1))
    return service, first, second


def test_exact_grid_masks_combine_as_new_multiclass_owner_and_undo_redo():
    service, left, right = combination_service()
    prepared = service.prepare_combination(('seg:left', 'seg:right'), 'Both lungs')
    assert prepared.overlap_voxels == 0
    assert not prepared.item.values.flags.writeable and not prepared.changed_indices.flags.writeable
    selected = service.commit_combination(prepared)
    assert len(service.maps()) == 3 and selected == service.selected
    combined = service.get(selected[0])
    assert combined.name == 'Both lungs' and [label.value for label in combined.labels] == [1, 2]
    assert [label.name for label in combined.labels] == ['Left lung', 'Right lung']
    assert combined.labels[0].color != combined.labels[1].color
    assert combined.labels[1].visible is False and combined.labels[1].locked is True
    assert combined.image_associations == (SegmentAssociation('ct'), SegmentAssociation('pet', (1,)))
    assert combined.values[1, 1, 1] == 1 and combined.values[1, 1, 3] == 2
    assert service.get('seg:left') is left and service.get('seg:right') is right

    service.history()
    assert len(service.maps()) == 2 and service.selected == ('seg:left', 1)
    service.history(True)
    restored = service.get(selected[0])
    np.testing.assert_array_equal(restored.values, combined.values)
    assert restored.labels == combined.labels and service.selected == selected


def test_combine_requires_explicit_overlap_policy_and_applies_order():
    service, left, right = combination_service(overlap=True)
    revision = service.revision
    with pytest.raises(ValueError, match='overlap in 1 voxel'):
        service.prepare_combination(('seg:left', 'seg:right'), 'Both lungs')
    assert service.revision == revision and service.maps() == (left, right)

    earlier = service.prepare_combination(('seg:left', 'seg:right'), 'Earlier', 'first')
    assert earlier.overlap_voxels == 1
    service.commit_combination(earlier)
    assert service.get(service.selected[0]).values[1, 1, 1] == 1
    service.history()

    later = service.prepare_combination(('seg:left', 'seg:right'), 'Later', 'last')
    service.commit_combination(later)
    assert service.get(service.selected[0]).values[1, 1, 1] == 2


@pytest.mark.parametrize('change, message', [('grid', 'same native voxel grid'),
                                              ('anchor', 'same reviewed coordinate anchor')])
def test_combine_refuses_unreviewed_geometry_changes(change, message):
    affine = np.diag((1., 2., 3., 1.)); affine[0, 3] = .01
    service, _, _ = combination_service(second_affine=affine if change == 'grid' else None,
                                         second_target='other' if change == 'anchor' else 'ct')
    with pytest.raises(ValueError, match=message):
        service.prepare_combination(('seg:left', 'seg:right'), 'Unsafe')


def test_combined_owner_project_roundtrip_preserves_sources_and_selection(editing_controller, tmp_path):
    c = editing_controller
    first = c.segmentation.selected
    stroke(c, [(2., 2.)])
    second = c.segment_tools.new(0, 'Right lung')
    stroke(c, [(6., 6.)])
    prepared = c.segmentation.prepare_combination((first[0], second[0]), 'Both lungs')
    combined = c.segmentation.commit_combination(prepared)
    expected = c.segmentation.get(combined[0])
    export = tmp_path/'both-lungs.nrrd'
    c.segment_tools.export(combined, export)
    np.testing.assert_array_equal(load_file(export)[0].pixels, expected.values)

    path = tmp_path/'combined.piriview'
    save(c, path)
    restored = controller(); reload_into(restored, path)
    assert len(restored.segmentation.maps()) == 3 and restored.segmentation.selected == combined
    actual = restored.segmentation.get(combined[0])
    np.testing.assert_array_equal(actual.values, expected.values)
    assert actual.labels == expected.labels and actual.image_associations == expected.image_associations
