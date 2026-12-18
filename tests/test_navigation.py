from piriview.navigation import NavigationService


def test_navigation_is_per_cell_and_restores_orientation_indices():
    nav = NavigationService(cell_count=4)
    nav.assign_series(0, 3)
    nav.assign_series(1, 7)
    nav.select_cell(0)
    nav.set_slice(0, 12)
    nav.set_orientation(0, "coronal")
    nav.set_slice(0, 5)
    nav.set_orientation(0, "axial")

    assert nav.active_cell_id() == 0
    assert nav.state(0).series_index == 3
    assert nav.state(0).orientation == "axial"
    assert nav.state(0).slice_index == 12
    assert nav.state(1).series_index == 7
    assert nav.state(1).slice_index == 0


def test_context_import_keeps_display_state_in_owner():
    nav = NavigationService(cell_count=2)
    nav.import_context(
        1,
        {
            "series_index": 4,
            "orientation": "sagittal",
            "slice": 9,
            "window_width": 400.0,
            "window_center": 40.0,
            "pet_display_min": 0.5,
            "pet_display_max": 6.0,
            "zoom": 1.25,
            "pan": [3.0, -2.0],
        },
    )
    state = nav.state(1)
    assert state.series_index == 4
    assert state.orientation == "sagittal"
    assert state.slice_index == 9
    assert state.window_width == 400.0
    assert state.window_center == 40.0
    assert state.pet_min == 0.5
    assert state.pet_max == 6.0
    assert state.zoom == 1.25
    assert state.pan == (3.0, -2.0)
