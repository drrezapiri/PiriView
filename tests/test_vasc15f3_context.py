"""Actual association authority, committed revisions and label identity migration."""
from dataclasses import asdict
import numpy as np
import pytest
from piriview.vascular.models import PathSource, VascularAnnotations
from piriview.app.vascular_segmentation import segmentation_binding
from piriview.imaging.transforms import RigidTransform
from piriview.segmentation.models import SegmentAssociation
from piriview.project.migrations import migrate_project_dict
from test_segment_associations import setup_pair,align


def test_binding_requires_approved_alignment_and_preserves_original_grid(tmp_path):
    c,ids,_,_,prepared=setup_pair(tmp_path,different_frames=True,reference='pet')
    c.commit_import(prepared);mask=c.segmentation.maps()[0];label=mask.labels[0]
    c.segmentation.select((mask.segmentation_id,label.value))
    source=PathSource.from_dataset(c.imaging.loaded_dataset(ids[0]))
    with pytest.raises(ValueError,match='approved'):segmentation_binding(c,source)
    transform=RigidTransform.from_controls((1,2,3),(0,0,90),(4,4,4));align(c,ids,transform)
    binding=segmentation_binding(c,source)
    assert binding.mask.values is mask.values
    expected=c.segmentation.mapping(mask,ids[0],c.imaging.image_coordinate_mapping).transform
    points=np.array(((0.,0.,0.),(1.,2.,3.)))
    np.testing.assert_allclose(binding.native(expected.points(points)),points@np.linalg.inv(mask.affine)[:3,:3].T+np.linalg.inv(mask.affine)[:3,3])
    before=binding.key;align(c,ids,RigidTransform(translation=(2,0,0)))
    assert segmentation_binding(c,source).key!=before
    c.set_series_coordinate_link(c.coordinate_link_options(0)[0],False)
    with pytest.raises(ValueError,match='approved'):segmentation_binding(c,source)


def test_style_selection_and_label_rename_do_not_change_quantitative_data_key(tmp_path):
    c,ids,_,_,prepared=setup_pair(tmp_path);c.commit_import(prepared)
    mask=c.segmentation.maps()[0];label=mask.labels[0];identity=(mask.segmentation_id,label.value)
    c.segmentation.select(identity);source=PathSource.from_dataset(c.imaging.loaded_dataset(ids[0]))
    initial=segmentation_binding(c,source)
    c.segmentation.update_label(identity,name='Renamed',visible=False,color=(30,40,50))
    assert segmentation_binding(c,source).key==initial.key
    c.segmentation.select(None);c.segmentation.select(identity)
    assert segmentation_binding(c,source).key==initial.key
    c.segmentation.delete_segment(identity)
    with pytest.raises(ValueError):segmentation_binding(c,source,identity,initial.label_id)
    # Reusing both the integer value and name cannot impersonate the old label.
    new=c.segmentation.create_segment(ids[0],mask.values.shape,mask.affine,'Renamed',map_id=mask.segmentation_id)
    if new[1]!=identity[1]:
        # This fixture has many integer labels. Compare the actual recycled id
        # when using the minimum label, which is always the initial one here.
        assert new[1]==min(l.value for l in mask.labels)
    assert c.segmentation.label(new)[1].label_id!=initial.label_id
    with pytest.raises(ValueError,match='missing'):segmentation_binding(c,source,new,initial.label_id)


def test_subset_membership_not_matching_shape_authorizes_label(tmp_path):
    c,ids,_,_,prepared=setup_pair(tmp_path);c.commit_import(prepared)
    mask=c.segmentation.maps()[0];one,two=mask.labels[:2]
    c.segmentation.select((mask.segmentation_id,one.value))
    c.segmentation.set_associations(mask.segmentation_id,(SegmentAssociation(ids[0],(two.value,)),))
    source=PathSource.from_dataset(c.imaging.loaded_dataset(ids[0]))
    with pytest.raises(ValueError,match='associated'):segmentation_binding(c,source)


def test_format44_migration_has_stable_label_identity_and_hidden_graphs():
    payload={'project_format_version':44,'masks':[{'segmentation_id':'seg:legacy','labels':[{'value':1}]}],
             'vascular_annotations':{'case_id':'legacy','schema_version':9,'paths':[],'views':[],'orthogonals':[]}}
    a=migrate_project_dict(payload);b=migrate_project_dict(payload)
    assert a['project_format_version']==46 and a['masks'][0]['labels'][0]['label_id']==b['masks'][0]['labels'][0]['label_id']
    assert a['vascular_annotations']['schema_version']==10
    assert 'label_id' not in payload['masks'][0]['labels'][0]


def test_legacy_schema_cannot_inject_new_graph_presentation():
    from piriview.vascular.views import VesselView
    old=VascularAnnotations().to_dict();old['schema_version']=9
    old['views']=[asdict(VesselView(0,'straightened','path','source',show_diameter=True))]
    # Legacy fields acquire historical defaults; they do not silently activate
    # calculations in old projects.
    restored=VascularAnnotations.from_dict(old)
    assert not restored.views[0].show_diameter


def test_quantitative_tokens_do_not_keep_obsolete_full_volume_alive():
    import gc
    from dataclasses import replace
    from weakref import ref
    from piriview.segmentation.service import SegmentationService
    from test_vasc15f3_geometry import phantom
    binding,_,_=phantom();service=SegmentationService();mask=binding.mask
    service.commit((mask,),replace_workspace=True)
    first=service.quantitative_token(mask.segmentation_id);weak=ref(mask.values)
    values=mask.values.copy();values[10,12,12]=0
    service._record(mask,replace(mask,values=values),np.flatnonzero(values!=mask.values),'Commit',None)
    del binding,mask;gc.collect()
    assert weak() is None,'Quantitative revision metadata must not pin departed voxel buffers'
    assert service.quantitative_token('seg:phantom')>first
