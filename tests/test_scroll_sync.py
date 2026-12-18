from dataclasses import FrozenInstanceError

import pytest

from piriview.navigation.core import Nav2NavigationCore
from piriview.navigation.models import ScrollSyncState, SliceTarget
from piriview.navigation.service import NavigationService


def navigation_with_views():
    nav = NavigationService(6)
    for cell_id, dataset_id, orientation, index in (
        (0, "first", "axial", 1), (1, "first", "axial", 6),
        (2, "first", "coronal", 3), (3, "other", "axial", 5),
        (4, "first", "axial", 4),
    ):
        nav.assign_series(cell_id, 0 if dataset_id == "first" else 1, context={
            "dataset_id": dataset_id, "orientation": orientation, "slice": index,
            "slice_count": 8, "window_center": cell_id * 10, "window_width": 400 + cell_id,
            "zoom": 1 + cell_id / 10, "pan": (cell_id, -cell_id),
            "pet_min": cell_id / 10, "pet_max": 5 + cell_id,
        })
    nav.select_cell(2)
    return nav


def enable_group(nav, members=(0, 1, 2, 3)):
    for cell_id in members:
        nav.set_scroll_sync_member(cell_id, True)
    nav.set_scroll_sync_enabled(True)


def test_sync_defaults_and_controls_do_not_move_images():
    nav = navigation_with_views()
    assert nav.scroll_sync() == ScrollSyncState()
    before = nav.snapshot()
    enable_group(nav)
    after = nav.snapshot()
    assert after["cells"] == before["cells"]
    assert after["nav2_active_cell_id"] == before["nav2_active_cell_id"]
    assert after["locator_source_cell_id"] == before["locator_source_cell_id"]
    assert nav.scroll_sync_targets(0) == (1,)
    assert nav.scroll_sync_targets(2) == ()
    with pytest.raises(FrozenInstanceError):
        nav.scroll_sync().enabled = False
    nav.set_scroll_sync_enabled(False)
    assert nav.scroll_sync().cell_ids == (0, 1, 2, 3)
    assert nav.scroll_sync_targets(0) == ()


def test_sync_copies_exact_index_and_only_slice_bookkeeping():
    nav = navigation_with_views()
    enable_group(nav)
    before = nav.snapshot()
    assert nav.navigate_slice(SliceTarget(0, "axial", 7, 8)) == (0, 1)
    assert nav.active_cell_id() == 2
    assert nav.locator_source_cell_id() == 0
    after = nav.snapshot()
    for cell_id in (2, 3, 4, 5):
        assert after["cells"][cell_id] == before["cells"][cell_id]
    for cell_id in (0, 1):
        assert nav.state(cell_id).slice_index == 7
        for field in ("series_index", "orientation", "window_center", "window_width",
                      "zoom", "pan", "pet_min", "pet_max"):
            assert after["cells"][cell_id][field] == before["cells"][cell_id][field]
    # Reverse direction: the hovered/commanded source drives the absolute index.
    assert nav.navigate_slice(SliceTarget(1, "axial", 0, 8)) == (1, 0)
    assert nav.locator_source_cell_id() == 1
    assert [nav.state(i).slice_index for i in (0, 1)] == [0, 0]


@pytest.mark.parametrize("mode", ["off", "source_excluded", "target_excluded"])
def test_excluded_or_disabled_views_scroll_independently(mode):
    nav = navigation_with_views()
    enable_group(nav)
    if mode == "off":
        nav.set_scroll_sync_enabled(False)
    else:
        nav.set_scroll_sync_member(0 if mode == "source_excluded" else 1, False)
    before = [nav.state(i).snapshot() for i in range(1, 6)]
    assert nav.navigate_slice(SliceTarget(0, "axial", 7, 8)) == (0,)
    assert [nav.state(i).snapshot() for i in range(1, 6)] == before


def test_orientation_changes_suspend_matching_and_restore_sync_slice_memory():
    nav = navigation_with_views()
    enable_group(nav, (0, 1))
    nav.navigate_slice(SliceTarget(0, "axial", 7, 8))
    nav.set_orientation(1, "coronal", slice_count=8)
    assert nav.scroll_sync().cell_ids == (0, 1)
    assert nav.scroll_sync_targets(0) == ()
    nav.navigate_slice(SliceTarget(0, "axial", 2, 8))
    nav.set_orientation(1, "axial", slice_count=8)
    assert nav.state(1).slice_index == 7  # switching alone never aligns it
    assert nav.scroll_sync_targets(0) == (1,)
    nav.navigate_slice(SliceTarget(0, "axial", 2, 8))
    assert nav.state(1).slice_index == 2


def test_matching_uses_dataset_identity_not_catalog_position():
    nav = navigation_with_views()
    context = nav.context(3)
    context["series_index"] = 0  # collision must not make another dataset compatible
    nav.import_context(3, context)
    enable_group(nav)
    assert nav.scroll_sync_targets(0) == (1,)


@pytest.mark.parametrize("action", ["clear", "reassign_same", "reassign_other", "import_other", "import_empty"])
def test_assignment_changes_remove_membership(action):
    nav = navigation_with_views()
    enable_group(nav, (0, 1))
    if action == "clear":
        nav.clear_cell(1)
    elif action.startswith("reassign"):
        nav.assign_series(1, 0, context={"dataset_id": "first" if action.endswith("same") else "other"})
    else:
        context = nav.context(1)
        context.update({"dataset_id": "other"} if action == "import_other" else {"series_index": None})
        nav.import_context(1, context)
    assert nav.scroll_sync().cell_ids == (0,)
    assert nav.scroll_sync_targets(0) == ()


@pytest.mark.parametrize("cell_id", [-1, 6, 0.5, 5])
def test_invalid_or_empty_member_is_rejected_without_allocating_cells(cell_id):
    nav = navigation_with_views()
    before = nav.snapshot()
    with pytest.raises(ValueError):
        nav.set_scroll_sync_member(cell_id, True)
    assert nav.snapshot() == before


@pytest.mark.parametrize("source", [
    SliceTarget(99, "axial", 1, 8), SliceTarget(5, "axial", 1, 8),
    SliceTarget(0, "coronal", 1, 8), SliceTarget(0, "axial", -1, 8),
    SliceTarget(0, "axial", 8, 8), SliceTarget(0, "axial", 0, 0),
    SliceTarget(0, "axial", 1.5, 8),
])
def test_invalid_slice_command_cannot_partially_move_a_group(source):
    nav = navigation_with_views()
    enable_group(nav)
    before = nav.snapshot()
    with pytest.raises(ValueError):
        nav.navigate_slice(source)
    assert nav.snapshot() == before


def test_membership_follows_assignment_when_core_swaps_cells():
    core = Nav2NavigationCore(3)
    core.assign_series(0, 0, {"dataset_id": "first"})
    core.assign_series(1, 1, {"dataset_id": "other"})
    core.assign_series(2, 0, {"dataset_id": "first"})
    core.scroll_sync = ScrollSyncState(True, (0, 2))
    core.swap_cells(0, 1)
    assert core.scroll_sync == ScrollSyncState(True, (1, 2))
    assert core.context_copy(1)["dataset_id"] == "first"
