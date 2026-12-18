"""Current-plane effects use original samples, one pending edit and sparse history."""
from dataclasses import replace
import numpy as np
import pytest
from piriview.core.slab import SlabMode, SlabSettings
from piriview.imaging.geometry import PlaneGeometry
from piriview.imaging.mpr import extract_plane
from piriview.segmentation.models import SegmentAssociation
from test_segment_editing import editing_controller, stroke
from test_project import save, reload_into


@pytest.mark.parametrize("orientation", ["axial", "coronal", "sagittal"])
def test_threshold_preview_apply_history_and_project(editing_controller, tmp_path, orientation):
    c = editing_controller
    c.set_orientation(0, orientation)
    c.set_slice(0, 3)
    _, _, _, dataset = c.segment_tools.source(0)
    pixels = extract_plane(dataset, orientation, 3).pixels
    lo, hi = np.percentile(pixels, (25, 75))
    expected = (pixels >= lo) & (pixels <= hi)
    original = c.segmentation.label()[0]
    nav = c.navigation.workspace_snapshot()
    count = c.segment_tools.preview_threshold(0, (lo, hi))
    assert count == expected.sum()
    assert c.segmentation.get(original.segmentation_id) is original
    np.testing.assert_array_equal(c.viewport_frame(0).label_planes[0].values != 0, expected)
    assert not c.segmentation.can_undo
    with pytest.raises(ValueError, match="stroke"):
        save(c, tmp_path / "pending.piriview")
    with pytest.raises(ValueError, match="Finish or cancel"):
        c.segment_tools.export(c.segmentation.selected, tmp_path / "pending.nii")
    c.apply_ct_window_preset(0, "Lung")
    assert c.segmentation.stroke is not None  # W/L does not alter eligibility
    c.segment_tools.apply_effect(0)
    actual = c.segmentation.label()[0].values.copy()
    assert np.count_nonzero(actual) == count
    assert c.segmentation.stroke is None and not c.segmentation.label()[0].values.flags.writeable
    c.segmentation.history()
    assert not c.segmentation.label()[0].values.any()
    c.segmentation.history(True)
    np.testing.assert_array_equal(c.segmentation.label()[0].values, actual)
    save(c, tmp_path / "committed.piriview")
    reload_into(c, tmp_path / "committed.piriview")
    np.testing.assert_array_equal(c.segmentation.label()[0].values, actual)
    assert c.segmentation.stroke is None


def test_threshold_cancel_noop_invalid_and_budget(editing_controller):
    c = editing_controller; s = c.segmentation
    original = s.label()[0]
    undo = len(s._undo)
    assert c.segment_tools.preview_threshold(0, (1e10, 1e10)) == 0
    c.segment_tools.apply_effect(0)
    assert len(s._undo) == undo
    c.segment_tools.preview_threshold(0, (-1e10, 1e10))
    s.cancel_stroke()
    assert s.label()[0] is original
    for threshold in ((10, 1), (float("nan"), 10), (0, float("inf"))):
        with pytest.raises(ValueError):
            c.segment_tools.preview_threshold(0, threshold)
        assert s.stroke is None and s.label()[0] is original
    s.HISTORY_BYTES = 1
    with pytest.raises(ValueError, match="undo budget"):
        c.segment_tools.preview_threshold(0, (-1e10, 1e10))
    assert s.stroke is None and s.label()[0] is original


@pytest.mark.parametrize("change", ["slice", "cell", "slab", "selection", "lock", "alignment"])
def test_effect_stale_targets_cannot_apply(editing_controller, change):
    c = editing_controller; s = c.segmentation
    c.segment_tools.preview_threshold(0, (-1e10, 1e10))
    if change == "slice": c.set_slice(0, 2)
    elif change == "cell": c.select_cell(1)
    elif change == "slab": c.set_slab(0, SlabSettings(SlabMode.MIP, 9))
    elif change == "selection": s.select(None)
    elif change == "lock": s.update_label(s.selected, locked=True)
    else:
        c.imaging._alignment_revision += 1  # simulate an external mapping revision
    with pytest.raises(ValueError):
        c.segment_tools.apply_effect(0)
    assert s.stroke is None and not s.maps()[0].values.any()


def test_threshold_locks_remove_and_cross_owner_protection(editing_controller):
    c = editing_controller; s = c.segmentation
    first = s.selected
    stroke(c, [(3., 3.)])
    s.update_label(first, locked=True)
    second = c.segment_tools.new(0, "Second", first[0])
    c.segment_tools.preview_threshold(0, (-1e10, 1e10))
    c.segment_tools.apply_effect(0)
    plane = c.viewport_frame(0).label_planes[0].values
    assert plane[3, 3] == first[1] and plane[3, 4] == second[1]
    c.segment_tools.preview_threshold(0, (-1e10, 1e10), erase=True)
    c.segment_tools.apply_effect(0)
    assert np.count_nonzero(s.label()[0].values) == 1
    third = c.segment_tools.new(0, "Other owner")
    c.segment_tools.preview_threshold(0, (-1e10, 1e10))
    c.segment_tools.apply_effect(0)
    assert c.viewport_frame(0).label_planes[1].values[3, 3] == 0
    assert c.viewport_frame(0).label_planes[1].values[3, 4] == third[1]


def test_threshold_nonfinite_and_native_grid_guards(editing_controller):
    c = editing_controller
    _, _, _, dataset = c.segment_tools.source(0)
    dataset.volume = dataset.volume.astype(float)
    dataset.volume[0, 1, :3] = [np.nan, np.inf, -np.inf]
    c.set_slice(0, 0)
    count = c.segment_tools.preview_threshold(0, (-1e10, 1e10))
    assert count == dataset.rows * dataset.columns - 3
    c.segmentation.cancel_stroke()
    c.set_slab(0, SlabSettings(SlabMode.AVERAGE, 5))
    with pytest.raises(ValueError, match="Slab Off"):
        c.segment_tools.preview_threshold(0, (0, 100))
