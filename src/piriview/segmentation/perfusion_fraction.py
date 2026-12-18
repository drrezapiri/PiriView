"""Read-only native-grid perfusion class counts; no image sampling or run history."""
from dataclasses import dataclass
import math
import numpy as np
from piriview.core.cancellation import cancellation_scope, check_cancelled
from piriview.quantification.models import Grid
from .processing_memory import require_memory

CHUNK = 262144


def class_roles(labels):
    """Persist roles when the generator assigns its two categorical values."""
    return {role: {'value': value, 'label_id': next(l.label_id for l in labels if l.value == value)}
            for role, value in (('defect', 1), ('normal', 2))}


def resolve_roles(item, record):
    labels = {l.value: l for l in item.labels}
    if len(labels) != len(item.labels):
        raise ValueError('Required perfusion labels have ambiguous values.')
    if 'class_roles' in record:
        roles = record['class_roles']
        if not isinstance(roles, dict) or set(roles) != {'defect', 'normal'}:
            raise ValueError('Required perfusion label identities are invalid.')
        chosen = []
        for role in ('defect', 'normal'):
            entry = roles[role]
            if not isinstance(entry, dict) or type(entry.get('value')) is not int:
                raise ValueError('Required perfusion label identities are invalid.')
            label = labels.get(entry['value'])
            if label is None or label.label_id != entry.get('label_id') or label.value <= 0:
                raise ValueError('Required perfusion labels are missing or replaced.')
            chosen.append(label)
    else:
        # LUNG-03/04 before explicit roles always assigned defect=1, normal=2.
        # Editable names are not evidence. Recreated manual labels cannot stand
        # in for a deleted derived class, even when they reuse its integer value.
        chosen = [labels.get(1), labels.get(2)]
        if any(l is None or l.origin != 'derived' for l in chosen):
            raise ValueError('Required perfusion labels are missing or replaced.')
    if chosen[0].value == chosen[1].value or chosen[0].label_id == chosen[1].label_id:
        raise ValueError('Required perfusion label identities are ambiguous.')
    return tuple((l.value, l.label_id) for l in chosen)


@dataclass(frozen=True)
class Fraction:
    defect_count: int
    normal_count: int
    defect_mm3: float
    normal_mm3: float
    percent: float


def calculate(snapshot, classes, cancel):
    values = snapshot.values
    if values.dtype.kind not in 'iu':
        raise ValueError('Segmentation data must contain integer labels.')
    grid = Grid(tuple(values.shape), tuple(snapshot.affine))
    voxel_mm3 = abs(float(np.linalg.det(grid.matrix[:3, :3])))
    if (len(classes) != 2 or any(type(v) is not int or v <= 0 for v in classes)
            or classes[0] == classes[1]):
        raise ValueError('Required perfusion classes are invalid.')
    require_memory(CHUNK * (2 * values.dtype.itemsize + 1), 'Quick Perfusion Defect')
    counts = [0, 0]
    # flat slices copy at most CHUNK integer values, including noncontiguous
    # snapshots; no whole-volume masks, bincount array or output labelmap.
    with cancellation_scope(cancel.is_set):
        for start in range(0, values.size, CHUNK):
            check_cancelled()
            block = values.flat[start:start + CHUNK]
            for i, value in enumerate(classes):
                counts[i] += int(np.count_nonzero(block == value))
        check_cancelled()
    total = sum(counts)
    if not total:
        raise ValueError('No classified perfusion volume.')
    volumes = [n * voxel_mm3 for n in counts]
    if not all(math.isfinite(v) for v in (*volumes, sum(volumes))):
        raise ValueError('Physical perfusion volume is invalid.')
    return Fraction(*counts, *volumes, 100.0 * counts[0] / total)
