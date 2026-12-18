"""Read optional local label sidecars. Source IDs are evidence, never a registration."""
from dataclasses import dataclass, field
import json
from pathlib import Path

FORMAT = "PiriView label map metadata"
_MAX_BYTES = 8 * 1024 * 1024


@dataclass(frozen=True)
class LabelMetadata:
    labels: dict[int, tuple[str, tuple[int, int, int] | None, bool, bool]] = field(default_factory=dict)
    identities: dict[int, str] = field(default_factory=dict)
    name: str | None = None
    native: bool = False
    warnings: tuple[str, ...] = ()


def _color(values, native):
    if values is None:
        return None
    if (not isinstance(values, list) or len(values) != 3
            or any(type(v) not in (float, int) or not 0 <= v <= 255 for v in values)):
        raise ValueError("Invalid label color")
    if native and any(type(v) is not int for v in values):
        raise ValueError("Expected integer RGB color components")
    scale = 255 if not native and max(values) <= 1 else 1
    return tuple(int(v * scale) for v in values)


def _decode(payload):
    if not isinstance(payload, dict):
        raise ValueError("Expected a JSON object")
    native = payload.get("format") == FORMAT
    if native and (type(payload.get("schema_version")) is not int or payload["schema_version"] != 1):
        raise ValueError("Unsupported PiriView label metadata version")
    names = payload.get("labels", payload)
    segments = payload.get("segments", [])
    if not isinstance(names, dict) or not isinstance(segments, list):
        raise ValueError("Invalid label metadata records")
    labels, identities, used_ids = {}, {}, set()
    for key, name in names.items():
        try:
            value = int(key)
        except ValueError:
            continue
        if value and isinstance(name, str) and name.strip():
            labels[value] = (name, None, True, False)
    for item in segments:
        if not isinstance(item, dict):
            raise ValueError("Invalid segment record")
        value = int(item.get("label", item.get("value", 0)))
        name = item.get("name")
        if not value or not isinstance(name, str) or not name.strip():
            continue
        visible, locked = item.get("visible", True), item.get("locked", False)
        if not native and visible in (0, 1) and locked in (0, 1):
            visible, locked = bool(visible), bool(locked)
        if type(visible) is not bool or type(locked) is not bool:
            raise ValueError("Invalid segment visibility or lock")
        labels[value] = (name, _color(item.get("color"), native), visible, locked)
        if native and "label_id" in item:
            identity = item["label_id"]
            if not isinstance(identity, str) or not 1 <= len(identity) <= 128 or identity in used_ids:
                raise ValueError("Invalid or duplicate segment label identity")
            used_ids.add(identity)
            identities[value] = identity
    if len(labels) > 4096 or any(not -(2**63) <= v < 2**63 for v in labels):
        raise ValueError("Label metadata exceeds supported label limits")
    name = payload.get("segmentation_name") if native else None
    if name is not None and not isinstance(name, str):
        raise ValueError("Invalid segmentation name")
    return LabelMetadata(labels, identities, name if name and name.strip() else None, native and bool(labels))


def read_label_metadata(path):
    source = Path(path)
    stem = source.name[:-7] if source.name.lower().endswith(".nii.gz") else source.stem
    for suffix in ("_labels.json", ".json"):
        sidecar = source.with_name(stem + suffix)
        try:
            with sidecar.open("rb") as stream:
                data = stream.read(_MAX_BYTES + 1)
            if len(data) > _MAX_BYTES:
                raise ValueError("Label metadata exceeds 8 MiB")
            return _decode(json.loads(data.decode("utf-8")))
        except FileNotFoundError:
            continue
        except (ValueError, TypeError, OverflowError, RecursionError, OSError) as error:
            return LabelMetadata(warnings=(f"Label names sidecar could not be read: {error}",))
    return LabelMetadata()
