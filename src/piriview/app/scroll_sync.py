"""Read-only coordination of Nav2 participants and imaging's spatial policy."""

from dataclasses import dataclass

from piriview.imaging.service import ImagingService
from piriview.imaging.synchronization import SliceMatchBasis, SliceMatchReason
from piriview.navigation.models import DatasetSliceTarget
from piriview.navigation.service import NavigationService


@dataclass(frozen=True)
class ScrollSyncLink:
    cell_id: int
    target: DatasetSliceTarget | None
    description: str
    coordinate_linked: bool = False


def plan_scroll_sync(
    navigation: NavigationService, imaging: ImagingService, source: DatasetSliceTarget,
) -> tuple[ScrollSyncLink, ...]:
    """Build addressed commands and explanations without changing any state."""
    exact = navigation.scroll_sync_targets(source.cell_id)
    links = []
    for cell_id in navigation.scroll_sync_candidates(source.cell_id):
        state = navigation.state(cell_id)
        dataset_id = str((navigation.context(cell_id) or {}).get("dataset_id", ""))
        if cell_id in exact:
            target = DatasetSliceTarget(cell_id, state.orientation, source.slice_index,
                                        source.slice_count, dataset_id)
            links.append(ScrollSyncLink(cell_id, target, "Same series: exact slice index"))
            continue
        match = imaging.cross_series_slice_match(
            source.dataset_id, source.orientation, source.slice_index, dataset_id, state.orientation,
            navigation.state(source.cell_id).oblique, state.oblique,
        )
        target = None
        description = match.reason.value
        if match.reason == SliceMatchReason.MATCHED:
            target = DatasetSliceTarget(cell_id, state.orientation, match.slice_index,
                                        imaging.plane_count(dataset_id, state.orientation, state.oblique), dataset_id)
            kind = ('Shared reference' if imaging.reference_id(source.dataset_id)==imaging.reference_id(dataset_id) else
                    'Fusion sources' if imaging.approved_fusion_pair(source.dataset_id,dataset_id) else 'PET/CT')
            description = f"{kind}: nearest patient plane ({match.distance_mm:.2f} mm apart)"
        coordinate_linked = imaging.coordinate_link(source.dataset_id, dataset_id) is not None
        if coordinate_linked:
            description = f"{(match.basis or SliceMatchBasis.USER_COORDINATES).value}: {description}"
        links.append(ScrollSyncLink(cell_id, target, description, coordinate_linked))
    return tuple(links)
