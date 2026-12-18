from dataclasses import replace

import pytest

from piriview.navigation.models import DatasetSliceTarget
from test_scroll_sync import enable_group, navigation_with_views


SOURCE = DatasetSliceTarget(0, "axial", 7, 8, "first")
TARGET = DatasetSliceTarget(3, "axial", 2, 4, "other")


def test_mapped_and_exact_peers_commit_together_without_display_or_selection_changes():
    nav = navigation_with_views()
    enable_group(nav)
    before = nav.snapshot()
    assert nav.navigate_slice(SOURCE, mapped_targets=(TARGET,)) == (0, 1, 3)
    assert [nav.state(i).slice_index for i in (0, 1, 3)] == [7, 7, 2]
    assert nav.active_cell_id() == 2 and nav.locator_source_cell_id() == 0
    for cell_id in (0, 1, 3):
        after = nav.state(cell_id).snapshot()
        for field in ("series_index", "orientation", "window_center", "window_width",
                      "pet_min", "pet_max", "pet_colormap", "zoom", "pan"):
            assert after[field] == before["cells"][cell_id][field]
    for cell_id in (2, 4, 5):
        assert nav.state(cell_id).snapshot() == before["cells"][cell_id]


@pytest.mark.parametrize("mutation", [
    "off", "source_excluded", "target_excluded", "hidden_source", "hidden_target",
    "source_reassigned", "target_reassigned", "source_orientation", "target_orientation",
    "duplicate", "source_as_target", "invalid_index", "noninteger_index", "invalid_cell",
])
def test_stale_or_invalid_plan_is_rejected_before_source_or_exact_peers_move(mutation):
    nav = navigation_with_views()
    enable_group(nav)
    targets = (TARGET,)
    if mutation == "off":
        nav.set_scroll_sync_enabled(False)
    elif mutation.endswith("excluded"):
        nav.set_scroll_sync_member(0 if mutation.startswith("source") else 3, False)
    elif mutation.startswith("hidden"):
        hidden = 0 if mutation.endswith("source") else 3
        nav.set_visible_cells(tuple(i for i in range(6) if i != hidden))
    elif mutation.endswith("reassigned"):
        cell_id = 0 if mutation.startswith("source") else 3
        context = nav.context(cell_id)
        context["dataset_id"] = "replacement"
        nav.import_context(cell_id, context)
        nav.set_scroll_sync_member(cell_id, True)  # identity check must still reject
    elif mutation.endswith("orientation"):
        nav.set_orientation(0 if mutation.startswith("source") else 3, "coronal", slice_count=8)
    elif mutation == "duplicate":
        targets = (TARGET, TARGET)
    elif mutation == "source_as_target":
        targets = (SOURCE,)
    elif mutation == "invalid_index":
        targets = (replace(TARGET, slice_index=4),)
    elif mutation == "noninteger_index":
        targets = (replace(TARGET, slice_index=1.5),)
    else:
        targets = (replace(TARGET, cell_id=99),)
    before = nav.snapshot()
    with pytest.raises(ValueError):
        nav.navigate_slice(SOURCE, mapped_targets=targets)
    assert nav.snapshot() == before
