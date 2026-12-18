"""Read-only workspace payload and source-value identity for project restoration."""
from dataclasses import asdict, dataclass, is_dataclass
from hashlib import sha256
import json
import math
import numpy as np


@dataclass(frozen=True)
class ImagingWorkspace:
    descriptors: tuple
    datasets: tuple
    links: tuple


def dataset_fingerprint(dataset) -> str:
    """Ignore file locations; retain original values, geometry and value semantics."""
    digest = sha256()
    array = getattr(dataset, "volume", None)
    if array is None:
        array = dataset.color_frames
    if array is not None:
        array = np.ascontiguousarray(array)
        digest.update(str(array.dtype).encode())
        digest.update(memoryview(array).cast("B"))
    def primitive(value):
        if is_dataclass(value):
            return primitive(asdict(value))
        if isinstance(value, dict):
            return {k: primitive(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [primitive(v) for v in value]
        value = value.item() if isinstance(value, np.generic) else value
        # Invalid source geometry can still be viewed axially. Record its exact
        # nonfinite marker without emitting nonstandard JSON numeric literals.
        return {"nonfinite": str(value)} if isinstance(value, float) and not math.isfinite(value) else value
    fields = (dataset.shape, dataset.modality, dataset.description, dataset.frame_geometries,
              dataset.mpr_geometry, dataset.pet_units, dataset.window_center, dataset.window_width, dataset.invert_grayscale)
    digest.update(json.dumps(primitive(fields), sort_keys=True, allow_nan=False, separators=(',', ':')).encode())
    return digest.hexdigest()
