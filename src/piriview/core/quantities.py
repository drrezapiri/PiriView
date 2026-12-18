"""Original scalar meaning supplied by imaging, never by display presets."""
from dataclasses import dataclass


EXPERIMENTAL_VALUE_LABEL = "experimental values (units unvalidated)"


def value_unit_label(semantics, unit_code=None):
    """Present recorded source meaning, including older experimental records.

    This does not change values, calibration, fingerprints or stored unit codes.
    """
    label = (EXPERIMENTAL_VALUE_LABEL if semantics.legacy_unvalidated
             else semantics.unit_label)
    if unit_code is None or unit_code == semantics.unit_code:
        return label
    if unit_code == semantics.unit_code + "^2":
        return f"{label}²"
    return None


@dataclass(frozen=True)
class ValueSemantics:
    quantity: str = "unknown"
    unit_code: str = "source_value"
    unit_label: str = "source values"
    evidence: tuple[str, ...] = ()
    mapping_id: str | None = None
    mapping_version: str | None = None
    mapping_applied: bool = False

    def __post_init__(self):
        for value in (self.quantity, self.unit_code, self.unit_label):
            if type(value) is not str or not value.strip() or len(value) > 128:
                raise ValueError("Invalid scalar semantics")
        if type(self.evidence) is not tuple or any(
            type(item) is not str or not item or len(item) > 1024 for item in self.evidence
        ) or len(self.evidence) > 32:
            raise ValueError("Invalid semantics evidence")
        if type(self.mapping_applied) is not bool:
            raise ValueError("Invalid mapping state")
        if (self.mapping_id is None) != (self.mapping_version is None):
            raise ValueError("Mapping identity and version must be supplied together")
        if self.mapping_id is not None and any(
            type(v) is not str or not v or len(v) > 128
            for v in (self.mapping_id, self.mapping_version)
        ):
            raise ValueError("Invalid mapping identity")
        if self.mapping_applied and self.mapping_id is None:
            raise ValueError("Applied mapping requires identity/version evidence")
        if self.unit_code != "source_value" and not self.evidence:
            raise ValueError("Known units require original-value evidence")

    @property
    def legacy_unvalidated(self):
        """Read-only compatibility marker on stored results and exported images."""
        return self.quantity == 'experimental_gsi_candidate'
