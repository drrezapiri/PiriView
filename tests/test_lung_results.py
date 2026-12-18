"""Identity/provenance membership and view-only physical segmentation sampling."""
from dataclasses import replace
from threading import Event
import json
import numpy as np
import pytest
from piriview.app import lung_results as results, lung_perfusion
from piriview.segmentation import perfusion
from piriview.segmentation.models import SegmentAssociation
from piriview.segmentation.service import sample_labels
from piriview.imaging.mpr import extract_plane
from test_lung_perfusion import masked_scene


def generated(c, identity):
    source = lung_perfusion.capture(c, identity)
    item = perfusion.generate(source, .2, Event())
    lung_perfusion.publish(c, source, item)
    return source, item


def test_membership_uses_provenance_not_names_or_same_case(tmp_path):
    c, identity = masked_scene(tmp_path)
    source, item = generated(c, identity)
    anatomical = source.background.masked_metadata['segmentation_id']
    unrelated = replace(item, segmentation_id='seg:unrelated', association='Reviewed', name='Lung perfusion')
    other_fusion = replace(item, segmentation_id='seg:other', association=item.association+'-other')
    wrong_source = replace(item, segmentation_id='seg:wrong', target_dataset_id='other')
    # A future independent result can carry explicit source provenance using the
    # existing persisted association field; this implements no processing package.
    record = json.loads(results.provenance(source, 'Independent result').split(': ', 1)[1])
    record['kind'] = 'postprocess'
    post = replace(item, segmentation_id='seg:post', name='Any editable name',
                   association='PiriView Lung result: '+json.dumps(record))
    c.segmentation.add_snapshots((unrelated, other_fusion, wrong_source, post), expected_revision=c.segmentation.revision)
    found = {r.segmentation_id: r.category for r in results.results(c, identity)}
    assert found == {anatomical:'Anatomical source', source.mask.segmentation_id:'MASK-01 copy',
                     item.segmentation_id:'Perfusion', post.segmentation_id:'POST PROCESS'}
    assert len(c.segmentation.maps()) == 7  # Ordinary catalogue is not filtered.
    assert results.results(c, None) == ()
    assert results.results(c, source.background.masked_metadata['fusion_id']) == ()
    from test_project import save, reload_into
    from test_file_import import controller
    c.segmentation.commit(tuple(m for m in c.segmentation.maps() if m.segmentation_id != wrong_source.segmentation_id), replace_workspace=True)
    save(c, tmp_path/'all-results.piriview')
    fresh = controller();reload_into(fresh, tmp_path/'all-results.piriview')
    assert results.results(fresh, identity) == results.results(c, identity)


@pytest.mark.parametrize('member', ['original', 'copy', 'perfusion'])
def test_exclusive_physical_display_is_read_only(tmp_path, member):
    c, identity = masked_scene(tmp_path, translation=5.)
    source, item = generated(c, identity)
    selected = {'original':source.background.masked_metadata['segmentation_id'],
                'copy':source.mask.segmentation_id, 'perfusion':item.segmentation_id}[member]
    before = c.segmentation.get(selected)
    for label in before.labels:c.segmentation.set_label_visible(selected, label.value, False)
    before = c.segmentation.get(selected)
    revision = c.segmentation.revision
    c.load_fusion_triplet(identity)
    navigation = c.navigation.workspace_snapshot()
    c.set_segment_display_provider(lambda target:results.display(c, identity, selected, target))
    for cell in range(3):
        frame = c.viewport_frame(cell)
        assert len(frame.label_planes) == 1
        layer = frame.label_planes[0]
        assert layer.labels and all(l.visible for l in layer.labels)
        target = c.imaging.reference_id(frame.dataset_id)
        request = results.display(c, identity, selected, target)[0]
        mapping = request.target_to_mask or c.imaging.coordinate_transform(target, before.target_dataset_id)
        expected = sample_labels(before, mapping.plane(frame.geometry), frame.pixels.shape)
        np.testing.assert_array_equal(layer.values, expected)
    assert c.segmentation.get(selected) is before
    assert c.segmentation.revision == revision
    assert c.navigation.workspace_snapshot() == navigation
    c.set_segment_display_provider(None)
    assert not any(l.visible for l in c.segmentation.get(selected).labels)
    assert len(c.viewport_frame(0).label_planes) >= 2


def test_incompatible_membership_geometry_and_provenance_fail_closed(tmp_path):
    c, identity = masked_scene(tmp_path)
    source, item = generated(c, identity)
    assert results.display(c, identity, item.segmentation_id, 'unrelated') == ()
    c.segmentation.set_associations(item.segmentation_id, (SegmentAssociation(source.background.dataset_id),))
    assert item.segmentation_id not in {r.segmentation_id for r in results.results(c, identity)}
    assert results.display(c, identity, item.segmentation_id, source.overlay.dataset_id) == ()
    original_id = source.background.masked_metadata['segmentation_id']
    original = c.segmentation.get(original_id)
    shifted = original.affine.copy();shifted[0,3] += 1
    c.segmentation.commit(tuple(replace(m, affine=shifted) if m is original else m
                                for m in c.segmentation.maps()), replace_workspace=True)
    assert results.display(c, identity, original_id, source.background.dataset_id) == ()
    source.overlay.masked_metadata['copied_segmentation']['segmentation_id'] = 'missing'
    assert results.results(c, identity) == ()


def test_unapproved_mapping_does_not_paint_on_overlay(tmp_path, monkeypatch):
    from piriview.imaging.coordinate_mapping import CoordinateMapping
    c, identity = masked_scene(tmp_path)
    source, item = generated(c, identity)
    plane = extract_plane(source.overlay, 'axial', 1)
    layers = c.segmentation.planes(source.overlay.dataset_id, plane.geometry, plane.pixels.shape,
        lambda *args:CoordinateMapping(None, 'Pending'),
        display=results.display(c, identity, item.segmentation_id, source.overlay.dataset_id))
    assert layers == ()
    monkeypatch.setattr(c.imaging, 'approved_fusion_pair', lambda *args:False)
    assert results.results(c, identity) == ()


def test_results_survive_project_roundtrip_and_editable_names(tmp_path):
    from test_project import save, reload_into
    from test_file_import import controller
    c, identity = masked_scene(tmp_path)
    source, item = generated(c, identity)
    c.segmentation.update_label((item.segmentation_id,1), name='Renamed finding')
    before = results.results(c, identity)
    save(c, tmp_path/'results.piriview')
    fresh = controller();reload_into(fresh, tmp_path/'results.piriview')
    assert results.results(fresh, identity) == before
    assert results.display(fresh, identity, item.segmentation_id, source.overlay.dataset_id)
    np.testing.assert_array_equal(fresh.segmentation.get(item.segmentation_id).values, item.values)


def test_another_fusion_of_same_masked_sources_keeps_results(tmp_path):
    from piriview.fusion.workspace import FusionWorkspace
    c, identity = masked_scene(tmp_path)
    source, item = generated(c, identity)
    workspace = FusionWorkspace(c.imaging)
    workspace.select_sources(source.background.dataset_id, source.overlay.dataset_id)
    other = workspace.commit(description='Another view of the same masked source', confirmed=True)
    assert other.dataset_id != identity
    assert results.results(c, other.dataset_id) == results.results(c, identity)
