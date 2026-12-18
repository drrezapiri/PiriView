"""Addressed read models and stale-request validation for series relationships."""

from dataclasses import dataclass

from piriview.imaging.relationships import CoordinateLinkStatus
from piriview.imaging.service import ImagingService
from piriview.navigation.service import NavigationService


@dataclass(frozen=True)
class CoordinateLinkOption:
    source_cell_id: int
    target_cell_id: int
    source_dataset_id: str
    target_dataset_id: str
    source_label: str
    target_label: str
    status: CoordinateLinkStatus
    catalog_revision: int


def _dataset_id(navigation: NavigationService, cell_id: int) -> str:
    if not navigation.is_cell_visible(cell_id) or not navigation.state(cell_id).assigned:
        return ""
    return str((navigation.context(cell_id) or {}).get("dataset_id", ""))


def coordinate_link_options(navigation: NavigationService, imaging: ImagingService,
                            source_cell_id: int) -> tuple[CoordinateLinkOption, ...]:
    source_id = _dataset_id(navigation, source_cell_id)
    if not source_id or imaging.loaded_dataset(source_id) is None:
        return ()

    def label(cell_id, dataset_id):
        series = imaging.series_by_id(dataset_id)
        return f"View {cell_id + 1}: {series.modality} — {series.description}"

    options = []
    for cell_id in navigation.visible_cell_ids():
        target_id = _dataset_id(navigation, cell_id)
        if not target_id or target_id == source_id or imaging.loaded_dataset(target_id) is None:
            continue
        options.append(CoordinateLinkOption(source_cell_id, cell_id, source_id, target_id,
                                            label(source_cell_id, source_id), label(cell_id, target_id),
                                            imaging.coordinate_link_status(source_id, target_id), imaging.catalog_revision))
    return tuple(options)


def apply_coordinate_link(navigation: NavigationService, imaging: ImagingService,
                          option: CoordinateLinkOption, enabled: bool) -> bool:
    if option.catalog_revision != imaging.catalog_revision:
        raise ValueError("The catalog changed. Reopen Series coordinate link and select the pair again.")
    for cell_id, dataset_id in ((option.source_cell_id, option.source_dataset_id),
                                (option.target_cell_id, option.target_dataset_id)):
        if _dataset_id(navigation, cell_id) != dataset_id:
            raise ValueError("A viewport changed. Reopen Series coordinate link and select the pair again.")
    return imaging.set_coordinate_link(option.source_dataset_id, option.target_dataset_id, enabled)
