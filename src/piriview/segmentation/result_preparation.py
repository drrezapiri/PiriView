"""Worker-time immutable results and bounded exact sparse Undo preparation."""
from dataclasses import dataclass
import numpy as np
from piriview.core.snapshots import immutable_array, immutable_patch, immutable_patch_bytes, is_immutable
from .effects import BATCH_SIZE, EffectResult, check_cancel
from .processing_memory import require_memory, report


@dataclass(frozen=True)
class PreparedChanges:
    # Source identity binds the delta to the captured revision. History stores
    # only the three sparse arrays, never this source lease or the full result.
    source: np.ndarray
    indices: np.ndarray
    before: np.ndarray
    after: np.ndarray
    touched_values: frozenset


def undo_bytes(count, dtype):
    return count * (8 + 2 * np.dtype(dtype).itemsize)


def check_history(count, dtype, limit):
    required = undo_bytes(count, dtype)
    if required > limit:
        raise ValueError(f"Post-processing needs {required / 1024**2:.1f} MiB of Undo payload; "
                         f"exceeds the separate Undo memory limit ({limit / 1024**2:.0f} MiB). "
                         "Choose fewer changed voxels.")


def _freeze(source, buffers, event):
    touched = set()
    for start in range(0, len(buffers[0]), BATCH_SIZE):
        check_cancel(event)
        touched.update(np.unique(buffers[1][start:start+BATCH_SIZE]).tolist())
        touched.update(np.unique(buffers[2][start:start+BATCH_SIZE]).tolist())
    # Freeze one array at a time, dropping each mutable allocation immediately.
    frozen = []
    while buffers:
        check_cancel(event)
        array = buffers.pop(0)
        frozen.append(immutable_array(array))
        del array
    check_cancel(event)
    return PreparedChanges(source, *frozen, frozenset(touched))


def changes_from_selection(source, selected, label, event, history_bytes):
    """Two bounded scans; no retained list plus concatenated index allocation."""
    old, new = source.reshape(-1), selected.reshape(-1)
    count = 0
    for start in range(0, source.size, BATCH_SIZE):
        check_cancel(event)
        stop = min(start+BATCH_SIZE, source.size)
        count += np.count_nonzero((old[start:stop] == label) != new[start:stop])
        check_history(count, source.dtype, history_bytes)
    count = int(count)
    if not count:
        empty = immutable_array(np.empty(0, source.dtype))
        return PreparedChanges(source, immutable_array(np.empty(0, np.int64)), empty, empty, frozenset())
    # Sparse arrays + the largest array while freezing + bounded detection work.
    # Resident source/selection/scratch are already excluded from OS availability.
    work = min(source.size, BATCH_SIZE) * (32 + 2 * source.dtype.itemsize)
    require_memory(undo_bytes(count, source.dtype) + count * max(8, source.dtype.itemsize) + work,
                   "Sparse Undo preparation")
    indices = np.empty(count, np.int64)
    before, after = np.empty(count, source.dtype), np.empty(count, source.dtype)
    offset = 0
    for start in range(0, source.size, BATCH_SIZE):
        check_cancel(event)
        stop = min(start+BATCH_SIZE, source.size)
        ids = np.flatnonzero((old[start:stop] == label) != new[start:stop]) + start
        end = offset + len(ids)
        indices[offset:end] = ids
        before[offset:end] = old[ids]
        after[offset:end] = np.where(new[ids], label, 0)
        offset = end
        report(86 + 6 * stop/source.size, "Preparing sparse Undo values")
    # Caller owns no aliases to these arrays during freezing.
    buffers = [indices, before, after]
    del indices, before, after
    return _freeze(source, buffers, event)


def changes_from_indices(source, indices, after, event, history_bytes):
    """Physical-plane adapter: its bounded, sorted native indices stay exact."""
    check_history(len(indices), source.dtype, history_bytes)
    require_memory(undo_bytes(len(indices), source.dtype) + len(indices)*max(8, source.dtype.itemsize),
                   "Physical-plane sparse Undo preparation")
    before = np.empty(len(indices), source.dtype)
    for start in range(0, len(indices), BATCH_SIZE):
        check_cancel(event)
        before[start:start+BATCH_SIZE] = source.flat[indices[start:start+BATCH_SIZE]]
    buffers = [indices, before, after]
    del indices, before, after
    return _freeze(source, buffers, event)


def result_from_changes(changes, event, *, capped=False, physical_size=None, physical_unit=""):
    """Called after processing scratch is released; preview and commit reuse it."""
    check_cancel(event)
    if len(changes.indices):
        require_memory(immutable_patch_bytes(changes.source), "Immutable result (Undo already resident)")
        report(92, "Preparing immutable result")
    elif not is_immutable(changes.source):
        require_memory(changes.source.nbytes, "Immutable physical-plane raster")
    values = immutable_patch(changes.source, changes.indices, changes.after,
                             checkpoint=lambda: check_cancel(event),
                             progress=lambda fraction: report(92 + 8*fraction, "Preparing immutable result"))
    return EffectResult(values, changes.indices, len(changes.indices), capped, physical_size,
                        physical_unit, changes)
