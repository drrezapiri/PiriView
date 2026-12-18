"""Shared Elements edits on immutable native-grid synthetic labelmaps."""
from dataclasses import replace
from threading import Event

import nibabel as nib
import numpy as np
import pytest

from piriview.app import lung_quick
from piriview.core.snapshots import is_immutable
from piriview.core.workspace import WorkspacePresentation
from piriview.segmentation.models import SegmentAssociation, SegmentLabel
from piriview.segmentation.perfusion_fraction import calculate
from test_file_import import controller
from test_lung_perfusion import masked_scene
from test_lung_results import generated
from test_project import reload_into, save
from test_segment_editing import element_service, editing_controller, stroke
from test_selective_export import read_case


def setup_mask(*, empty=False, shape=None):
    service = element_service()
    old, = service.maps()
    values = old.values.astype(np.uint8)
    if shape:
        values = np.zeros(shape, np.uint8)
        values[0, :2] = 7
    if not empty:
        values[3, 3, 5] = 2  # shares a face with the two-voxel source region
    values[1, 4, 1] = 9
    labels = (*old.labels, SegmentLabel(2, "Region", (22, 33, 44), origin="imported"),
              SegmentLabel(9, "Other", (3, 6, 9), locked=True))
    mask = replace(old, values=values, labels=labels, associations=(
        SegmentAssociation("image"), SegmentAssociation("peer", (7, 2))))
    service.commit((mask,), replace_workspace=True)
    service.select((mask.segmentation_id, 7))
    return service, mask, (mask.segmentation_id, labels[1].label_id)


@pytest.mark.parametrize("amount,empty", [(1, False), (2, False), (3, True)])
def test_exact_moves_and_atomic_history(amount, empty):
    s, before, destination = setup_mask(empty=empty)
    snapshot = s.calculate_elements()
    components = snapshot.elements[:amount]
    chosen = tuple(e.value for e in components)
    expected = before.values.copy()
    expected[np.isin(snapshot.labels, chosen)] = 2
    s.change_elements(snapshot, chosen, destination=destination, source_id="peer")
    after = s.get(before.segmentation_id)
    np.testing.assert_array_equal(after.values, expected)
    np.testing.assert_array_equal(after.values != 0, before.values != 0)
    moved_ml = sum(e.volume_ml for e in components)
    assert moved_ml == pytest.approx(.024 * (np.sum(after.values == 2) - np.sum(before.values == 2)))
    assert s.selected == snapshot.identity and after.affine is before.affine
    assert after.image_associations == before.image_associations and is_immutable(after.values)
    assert [replace(x, last_edited_by=y.last_edited_by) for x, y in zip(after.labels, before.labels)] == list(before.labels)
    assert [x.label_id for x in after.labels] == [x.label_id for x in before.labels]
    assert after.labels[2] is before.labels[2]
    assert len(s.calculate_elements().elements) == 3 - amount
    s.select((before.segmentation_id, 2))
    if not empty:
        assert s.calculate_elements().elements[0].voxels == 3
    s.history()
    np.testing.assert_array_equal(s.label()[0].values, before.values)
    assert not s.can_undo and s.can_redo
    s.history(True)
    np.testing.assert_array_equal(s.label()[0].values, expected)


@pytest.mark.parametrize("condition", ["same", "foreign", "missing", "locked_destination",
                         "locked_source", "subset", "reference", "contour", "removed", "stale"])
def test_refused_move_preserves_owner_and_history(condition):
    s, mask, dest = setup_mask()
    if condition.startswith("locked"):
        s.update_label((mask.segmentation_id, 7 if condition == "locked_source" else 2), locked=True)
    if condition == "removed":
        s.set_associations(mask.segmentation_id, (SegmentAssociation("image"),))
    if condition == "subset":
        s.set_associations(mask.segmentation_id, (SegmentAssociation("image", (7,)),))
    snapshot = s.calculate_elements()
    if condition == "same":
        dest = (mask.segmentation_id, mask.labels[0].label_id)
    if condition == "missing":
        dest = (mask.segmentation_id, "missing")
    if condition == "foreign":
        dest = ("another-mask", dest[1])
    if condition == "reference":
        s.set_read_only_masks([mask.segmentation_id])
    if condition == "contour":
        s._contour_draft = object()
    if condition == "removed":
        s.delete_segment((mask.segmentation_id, 2))
    if condition == "stale":
        s.update_label(s.selected, name="Changed")
    owner = s.get(mask.segmentation_id)
    revision = s.revision
    history = (s.can_undo, s.can_redo)
    with pytest.raises(ValueError):
        s.change_elements(snapshot, (1,), destination=dest)
    assert s.get(mask.segmentation_id) is owner and s.revision == revision
    assert (s.can_undo, s.can_redo) == history


def test_large_sparse_edit_and_memory_refusal(monkeypatch):
    from piriview.segmentation import processing_memory
    s, mask, dest = setup_mask(empty=True, shape=(128, 256, 256))
    snapshot = s.calculate_elements()
    with monkeypatch.context() as m:
        m.setattr(processing_memory, "memory_budget", lambda: 1024)
        with pytest.raises(ValueError, match="RAM"):
            s.change_elements(snapshot, (1,), destination=dest)
    assert not s.can_undo and s.get(mask.segmentation_id) is mask
    s.change_elements(snapshot, (1,), destination=dest)
    action = s._undo[-1]
    assert action.bytes == 512 * (8 + 2)
    np.testing.assert_array_equal(s.label()[0].values == 2, mask.values == 7)


def test_case_edit_permission_and_cancel(editing_controller):
    c = editing_controller
    s = c.segmentation
    old = s.selected
    stroke(c, [(2., 2.)])
    c.segment_tools.new(0, "Destination", old[0])
    dest = (old[0], s.label()[1].label_id)
    s.select(old)
    snapshot = s.calculate_elements()
    mask = s.label()[0]
    c.segment_tools.editable = lambda: False
    with pytest.raises(ValueError, match="permit"):
        c.segment_tools.change_elements(0, snapshot, (1,), destination=dest)
    assert s.label()[0] is mask


def test_lung_fraction_roundtrip_and_selective_export(tmp_path):
    c, fusion = masked_scene(tmp_path)
    _, item = generated(c, fusion)
    s = c.segmentation
    c.load_fusion_triplet(fusion)
    s.select((item.segmentation_id, 1))
    before = lung_quick.capture(c, fusion, item.segmentation_id)
    f1 = calculate(before.snapshot, before.classes, Event())
    reviewed = s.calculate_elements()
    first = reviewed.elements[0]
    c.segment_tools.change_elements(0, reviewed, (first.value,),
                                    destination=(item.segmentation_id, item.labels[1].label_id))
    after = lung_quick.capture(c, fusion, item.segmentation_id)
    f2 = calculate(after.snapshot, after.classes, Event())
    assert after.key != before.key
    assert f2.defect_mm3 == pytest.approx(f1.defect_mm3 - first.volume_ml * 1000)
    assert f2.normal_mm3 == pytest.approx(f1.normal_mm3 + first.volume_ml * 1000)
    assert f2.percent < f1.percent
    mask = s.label()[0]
    path = tmp_path / 'edited.piriview'
    doc, resolver = save(c, path, WorkspacePresentation(layout="1+2"))
    fresh = controller()
    reload_into(fresh, path, doc, resolver)
    restored = fresh.segmentation.get(mask.segmentation_id)
    np.testing.assert_array_equal(restored.values, mask.values)
    np.testing.assert_array_equal(restored.affine, mask.affine)
    assert restored.labels == mask.labels and restored.image_associations == mask.image_associations
    root, manifest = read_case(fresh.capture_project(doc.ui_state), tmp_path/'export',
                               image_ids=(), segmentation_ids={mask.segmentation_id}, include_names=True)
    row, = manifest['segmentations']
    assert row['reference_image'] is None and len(row['associations']) == len(mask.image_associations)
    np.testing.assert_array_equal(np.asarray(nib.load(root / row['file']).dataobj).T, mask.values)
    from piriview.imaging.file_loader import load_file
    from piriview.segmentation.service import import_labels
    volume, = load_file(root / row['file'])
    imported, warnings = import_labels(volume, mask.target_dataset_id, mask.association)
    assert not warnings
    assert [(v.label_id, v.name, v.color) for v in imported.labels] == [
        (v.label_id, v.name, v.color) for v in mask.labels]
    np.testing.assert_array_equal(imported.values, mask.values)
    c.select_three_d_segmentation(mask.segmentation_id)
    scene = c.three_d_scene()
    assert scene.mask_values is mask.values and scene.heatmap_sources


def test_twenty_ml_move_preserves_classified_volume_and_statistics():
    from piriview.quantification import Grid, MetricRequest, VolumeInputs, VolumeSpec
    from piriview.quantification import calculate as statistics
    s, old, dest = setup_mask()
    # 1 mm³ voxels. The first component is 20 mL, the second 10 mL.
    values = np.full((61, 20, 50), 2, np.uint8)
    values[:20] = 7
    values[30:40] = 7
    values[-1] = 0
    mask = replace(old, values=values, affine=np.eye(4))
    s.commit((mask,), replace_workspace=True)
    s.select((mask.segmentation_id, 7))
    reviewed = s.calculate_elements()
    assert [e.volume_ml for e in reviewed.elements] == [20, 10]
    s.change_elements(reviewed, (reviewed.elements[0].value,), destination=dest)
    after = s.label()[0]
    grid = Grid(mask.values.shape, tuple(map(float, mask.affine.flat)))
    def volumes(pixels):
        return [statistics(VolumeSpec('region', value, metrics=(MetricRequest('volume_mm3'),)),
                           VolumeInputs(pixels, grid)).metric('volume_mm3').value / 1000
                for value in (7, 2)]
    assert volumes(mask.values) == [30, 30]
    assert volumes(after.values) == [10, 50]
    np.testing.assert_array_equal(mask.values != 0, after.values != 0)
