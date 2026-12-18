"""PET source metadata; no SUV computation or display range ownership."""

from dataclasses import dataclass


def is_pet_modality(modality: str) -> bool:
    return str(modality).strip().upper() in {"PT", "PET"}


def scalar_value_units(dataset) -> str:
    """Describe preserved scalar values without inventing quantitative units."""
    from piriview.core.quantities import value_unit_label
    if dataset.value_semantics.unit_code != "source_value":
        return value_unit_label(dataset.value_semantics)
    if dataset.value_semantics.legacy_unvalidated:
        return value_unit_label(dataset.value_semantics)
    if is_pet_modality(dataset.modality):
        return dataset.pet_units.label
    return value_unit_label(dataset.value_semantics)


@dataclass(frozen=True)
class PetValueUnits:
    code: str = ""
    suv_type: str = ""
    consistent: bool = True

    @property
    def label(self) -> str:
        if not self.consistent:
            return "Inconsistent source units"
        if not self.code:
            return "Unknown source units"
        label = {"BQML": "Bq/mL", "GML": "g/mL", "CNTS": "counts",
                 "CPS": "counts/s", "NONE": "unitless", "PCNT": "%"}.get(self.code, self.code)
        # Preserve explicitly supplied SUV metadata without assigning a type to
        # unknown/vendor units or pretending PiriView calculated these values.
        if self.suv_type and self.code in {"GML", "CM2ML"}:
            label += f" (source SUV {self.suv_type})"
        return label
