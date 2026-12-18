"""Metadata-only read model for a cell's source(s); never reads pixels or guesses identity."""
from dataclasses import dataclass
from datetime import datetime
from piriview.fusion.models import FusionSeriesDescriptor
from piriview.imaging.models import PatientIdentity


@dataclass(frozen=True)
class CellIdentity:
    cell_id: int | None
    patient_id: str = "—"
    patient_name: str = "—"
    study_date: str = "—"
    modality: str = "—"
    series: str = "—"


def cell_identity(controller, cell_id):
    if cell_id is None:
        return CellIdentity(None)
    context = controller.navigation.context(cell_id) or {}
    adapter = getattr(controller,'derived_views',{}).get(cell_id)
    identity = adapter.source_id if adapter is not None else context.get("dataset_id")
    if not identity:
        return CellIdentity(cell_id)
    source = controller.imaging.series_by_id(identity)
    if source is None:
        return CellIdentity(cell_id)
    sources = (controller.imaging.series_by_id(source.base_dataset_id),
               controller.imaging.series_by_id(source.overlay_dataset_id)) if isinstance(source, FusionSeriesDescriptor) else (source,)
    metadata = [getattr(controller.imaging.loaded_dataset(s.dataset_id), "identity", PatientIdentity()) for s in sources]
    def combined(field):
        values = [getattr(m, field) or "—" for m in metadata]
        if field == "study_date":
            def date(value):
                try:
                    return datetime.strptime(value, "%Y%m%d").strftime("%d %b %Y") if len(value) == 8 else value
                except ValueError:
                    return value
            values = [date(v) for v in values]
        if len(set(values)) == 1:
            return values[0]
        return " | ".join(f"{s.modality}: {v}" for s, v in zip(sources, values))
    names = [((f"{s.series_number} · " if s.series_number is not None else "") + (s.description or "Unnamed series")) for s in sources]
    return CellIdentity(cell_id, combined("patient_id"), combined("patient_name"), combined("study_date"),
                        " + ".join(s.modality or "Image" for s in sources), " | ".join(names))
