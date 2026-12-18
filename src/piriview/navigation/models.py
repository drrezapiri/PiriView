"""Typed navigation commands and selections; no image or widget ownership."""

from dataclasses import dataclass


@dataclass(frozen=True)
class CrosshairSelection:
    source_cell_id: int
    dataset_id: str
    patient_point: tuple[float, float, float]


@dataclass(frozen=True)
class SliceTarget:
    cell_id: int
    orientation: str
    slice_index: int
    slice_count: int


@dataclass(frozen=True)
class DatasetSliceTarget(SliceTarget):
    """A mapped target bound to the dataset used to calculate its index."""

    dataset_id: str


@dataclass(frozen=True)
class ScrollSyncState:
    enabled: bool = False
    cell_ids: tuple[int, ...] = ()
