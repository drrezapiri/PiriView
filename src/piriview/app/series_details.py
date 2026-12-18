"""Read-only report joining imaging metadata and addressed Nav2 view state."""

from piriview import __version__
from piriview.app.scroll_sync import plan_scroll_sync
from piriview.imaging.diagnostics import diagnostic_value
from piriview.imaging.service import ImagingService
from piriview.navigation.models import DatasetSliceTarget
from piriview.navigation.service import NavigationService


def build_series_report(imaging: ImagingService, navigation: NavigationService,
                        selected_dataset_id: str) -> str:
    if imaging.series_by_id(selected_dataset_id) is None:
        raise KeyError(selected_dataset_id)
    assigned = {}
    for cell_id in range(navigation.cell_count):
        state = navigation.state(cell_id)
        dataset_id = str((navigation.context(cell_id) or {}).get("dataset_id", ""))
        if state.assigned and dataset_id:
            assigned[cell_id] = dataset_id
    dataset_ids = tuple(dict.fromkeys((selected_dataset_id, *assigned.values())))
    labels = {dataset_id: f"Series {index + 1}" for index, dataset_id in enumerate(dataset_ids)}
    lines = [f"PiriView {__version__} — Series details and sync diagnostics",
             "Selected list item: Series 1",
             "Patient identity tags, dates, file paths and pixels are omitted.",
             "Source descriptions and UIDs are retained. This is not an anonymized report.",
             "Snapshot only: opening/copying this report does not change navigation or sync."]
    for dataset_id in dataset_ids:
        lines.extend(("", f"=== {labels[dataset_id]} ==="))
        details = imaging.series_diagnostics(dataset_id)
        lines.extend(f"{name}: {value}" for name, value in details.fields)

    sync = navigation.scroll_sync()
    lines.extend(("", "=== Viewports ===", f"Sync scrolling enabled: {sync.enabled}"))
    for cell_id in range(navigation.cell_count):
        state = navigation.state(cell_id)
        label = labels.get(assigned.get(cell_id), "Empty")
        lines.append(f"View {cell_id + 1} (cell_id={cell_id}): {label}; "
                     f"visible={navigation.is_cell_visible(cell_id)}; "
                     f"included={cell_id in sync.cell_ids}; "
                     f"active={cell_id == navigation.active_cell_id()}")
        if cell_id not in assigned:
            continue
        lines.append(f"  Orientation={state.orientation}; slice index (zero-based)={state.slice_index}")
        if state.oblique is not None:
            lines.append(f"  Oblique normal: {diagnostic_value(state.oblique.normal)}; scroll step={state.oblique.step_mm:g} mm")
        slab = navigation.slab_settings(cell_id)
        lines.append(f"  Slab={slab.mode.value}; requested thickness={slab.thickness_mm:g} mm; "
                     "navigation/tools use the centre plane")
        if imaging.reference_dataset(assigned[cell_id]) is not None:
            plane = imaging.plane(assigned[cell_id], state.orientation, state.slice_index, state.oblique)
            if plane.geometry is not None:
                centre = plane.geometry.patient_point((plane.pixels.shape[0] - 1) / 2,
                                                       (plane.pixels.shape[1] - 1) / 2)
                lines.append(f"  Plane centre (mm): {diagnostic_value(centre)}")

    lines.extend(("", "=== Directional sync at the displayed slices ===",
                  "Eligibility reflects visibility, membership and the sync toggle.",
                  "Pair check also runs for ineligible views; it does not enable or move them."))
    if len(assigned) < 2:
        lines.append("Assign both series to viewports to include directional sync checks.")
    for source_cell, source_id in assigned.items():
        source = navigation.state(source_cell)
        # Assigned UI views are loaded. Guard this read-only boundary for clients
        # restoring metadata-only state, so diagnostics cannot populate the cache.
        loaded = imaging.reference_dataset(source_id) is not None
        candidates = navigation.scroll_sync_candidates(source_cell)
        links = {}
        if loaded and all(imaging.reference_dataset(assigned[c]) is not None for c in candidates):
            command = DatasetSliceTarget(source_cell, source.orientation, source.slice_index,
                                         imaging.plane_count(source_id, source.orientation, source.oblique), source_id)
            links = {link.cell_id: link for link in plan_scroll_sync(navigation, imaging, command)}
        for target_cell, target_id in assigned.items():
            if source_cell == target_cell:
                continue
            target = navigation.state(target_cell)
            reasons = []
            if not sync.enabled:
                reasons.append("sync off")
            for role, cell_id in (("source", source_cell), ("target", target_cell)):
                if not navigation.is_cell_visible(cell_id):
                    reasons.append(f"{role} hidden")
                if cell_id not in sync.cell_ids:
                    reasons.append(f"{role} excluded")
            eligibility = ", ".join(reasons) or "eligible"
            lines.append(f"View {source_cell + 1} -> View {target_cell + 1}: {eligibility}")
            relationship = imaging.coordinate_link(source_id, target_id)
            lines.append("  Coordinate link: " + (f"User-declared pair mapping; rotation={relationship.transform.rotation}; translation mm={relationship.transform.translation}; session only"
                                                  if relationship is not None else "None"))
            basis = imaging.spatial_pair_basis(source_id, target_id)
            lines.append("  Crosshair/locator coordinates: " + (basis.value if basis is not None else "Unavailable"))
            scroll_basis=imaging.scroll_pair_basis(source_id,target_id)
            lines.append("  Scrolling coordinates: " + (scroll_basis.value if scroll_basis is not None else "Unavailable"))
            lines.append("  Spatial tools use visible views independently of scrolling Sync; point/line coverage still applies.")
            if not loaded or imaging.reference_dataset(target_id) is None:
                lines.append("  Pair check: unavailable; source or target pixels not loaded")
                continue
            if source_id == target_id and source.orientation == target.orientation and (source.orientation != "oblique" or source.oblique == target.oblique):
                result = f"Same series: exact slice index {source.slice_index}"
            else:
                match = imaging.cross_series_slice_match(source_id, source.orientation, source.slice_index,
                                                         target_id, target.orientation, source.oblique, target.oblique)
                result = match.reason.value
                if match.slice_index is not None:
                    result += f"; target index={match.slice_index}; distance={match.distance_mm:.6g} mm"
                if match.basis is not None:
                    result += f"; basis={match.basis.value}"
            lines.append(f"  Pair check: {result}")
            link = links.get(target_cell)
            if link is not None:
                lines.append(f"  Current scroll plan: {'linked' if link.target else 'skipped'}; {link.description}")
    return "\n".join(lines) + "\n"
