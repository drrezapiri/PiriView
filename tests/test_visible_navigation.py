import pytest

from piriview.navigation.models import CrosshairSelection, SliceTarget
from test_scroll_sync import enable_group, navigation_with_views


@pytest.mark.parametrize("visible", [(), (0, 0), (-1,), (6,), (0, 99), (True,), (1.0,), ("0",)])
def test_invalid_visibility_is_atomic_and_never_allocates_cells(visible):
    nav = navigation_with_views()
    before = nav.snapshot()
    with pytest.raises(ValueError):
        nav.set_visible_cells(visible)
    assert nav.snapshot() == before


def test_visibility_preserves_payloads_membership_and_point_with_explicit_fallback():
    nav = navigation_with_views()
    enable_group(nav)
    nav.move_to_patient_point(CrosshairSelection(2, "first", (1, 2, 3)),
                              (SliceTarget(2, "coronal", 3, 8),))
    before = nav.snapshot()
    for visible in ((0,), (0, 1), (0, 1, 2), (0, 1, 2, 3), (3, 1), (5,)):
        nav.set_visible_cells(visible)
        assert nav.active_cell_id() in visible
        assert nav.snapshot()["visible_cell_ids"] == visible
        assert nav.snapshot()["cells"] == before["cells"]
        assert nav.snapshot()["crosshair"] == before["crosshair"]
        assert nav.snapshot()["scroll_sync"] == before["scroll_sync"]
    assert nav.active_cell_id() == 5
    assert nav.locator_source_cell_id() is None  # fallback is empty


def test_visibility_is_explicit_ids_and_restored_members_wait_for_next_scroll():
    nav = navigation_with_views()
    enable_group(nav, (0, 1, 4))
    nav.set_visible_cells((4, 0))  # not a prefix or a visible count
    assert nav.scroll_sync_targets(0) == (4,)
    assert nav.scroll_sync_targets(1) == ()
    hidden = nav.state(1).snapshot()
    nav.navigate_slice(SliceTarget(0, "axial", 7, 8))
    assert nav.state(4).slice_index == 7
    assert nav.state(1).snapshot() == hidden
    nav.set_visible_cells((0,))
    nav.navigate_slice(SliceTarget(0, "axial", 0, 8))
    assert nav.state(4).slice_index == 7
    nav.set_visible_cells((0, 1, 4))
    assert [nav.state(i).slice_index for i in (0, 1, 4)] == [0, 6, 7]
    nav.navigate_slice(SliceTarget(0, "axial", 0, 8))
    assert [nav.state(i).slice_index for i in (0, 1, 4)] == [0, 0, 0]


@pytest.mark.parametrize("action", ["select", "scroll", "point_source", "point_target"])
def test_hidden_commands_cannot_partially_move_visible_cells(action):
    nav = navigation_with_views()
    enable_group(nav)
    nav.set_visible_cells((0,))
    before = nav.snapshot()
    with pytest.raises(ValueError):
        if action == "select":
            nav.select_cell(1)
        elif action == "scroll":
            nav.navigate_slice(SliceTarget(1, "axial", 7, 8))
        else:
            nav.move_to_patient_point(
                CrosshairSelection(1 if action == "point_source" else 0, "first", (1, 2, 3)),
                (SliceTarget(0, "axial", 7, 8), SliceTarget(1, "axial", 7, 8)),
            )
    assert nav.snapshot() == before
