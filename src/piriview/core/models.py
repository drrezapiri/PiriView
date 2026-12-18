from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Mapping


@dataclass(frozen=True)
class DatasetDescriptor:
    """Stable identity and metadata for one loaded dataset.

    Pixel data and navigation state deliberately do not live here.
    """

    dataset_id: str
    source_type: str
    source_path: str = ""
    series_uid: str = ""
    study_uid: str = ""
    modality: str = ""
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "DatasetDescriptor":
        return cls(
            dataset_id=str(payload.get("dataset_id", "")),
            source_type=str(payload.get("source_type", "")),
            source_path=str(payload.get("source_path", "")),
            series_uid=str(payload.get("series_uid", "")),
            study_uid=str(payload.get("study_uid", "")),
            modality=str(payload.get("modality", "")),
            description=str(payload.get("description", "")),
        )
