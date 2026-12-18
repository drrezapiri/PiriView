"""Immutable committed storage and owner-issued quantitative leases (no Qt).

A bytes backing store closes NumPy's writable-alias escape hatch. Constructors
pay once when new data are committed; metadata replacements reuse the storage.
Keeping the ndarray alive is the lease: owners replace buffers, never mutate them.
"""
from dataclasses import dataclass, field
from io import BytesIO
import sys
import numpy as np
from piriview.core.provenance import Attribution, LEGACY_ATTRIBUTION
from piriview.core.quantities import ValueSemantics


def immutable_backing(array):
    base = array
    while isinstance(base, np.ndarray):
        base = base.base
    return base if isinstance(base, bytes) else None


def is_immutable(array):
    return immutable_backing(array) is not None and not array.flags.writeable


def immutable_array(array):
    array = np.asarray(array)
    if array.dtype.hasobject:
        raise ValueError("Committed arrays cannot contain Python objects")
    if is_immutable(array) and array.flags.c_contiguous:
        return array
    return np.frombuffer(array.tobytes(order="C"), dtype=array.dtype).reshape(array.shape)


PATCH_BATCH = 65536


def _direct_patch(array):
    backing = immutable_backing(array)
    return (sys.implementation.name == "cpython" and backing is not None and
            array.flags.c_contiguous and len(backing) == array.nbytes)


def immutable_patch_bytes(array):
    """Incremental peak, excluding the resident source and sparse change arrays.

    CPython BytesIO retains exact bytes on construction, unshares once on the
    first write and transfers its exact-sized bytes on getvalue. Never export a
    writable buffer or resize it. Other interpreters use the two-copy fallback.
    A block copy and relative int64 indices are the only NumPy work arrays.
    """
    copies = 1 if _direct_patch(array) else 2
    return copies * array.nbytes + min(array.size, PATCH_BATCH) * (array.dtype.itemsize + 8)


def immutable_patch(array, indices, values, *, checkpoint=lambda: None, progress=None):
    """Apply sorted, unique sparse replacements without exposing mutable storage.

    Inputs must be validated by the preparing worker. Every output is independent
    of the source and temporary chunks; no temporary file becomes committed data.
    """
    if not len(indices):
        return array
    backing = immutable_backing(array)
    checkpoint()
    if not _direct_patch(array):
        output = array.copy()
        for start in range(0, len(indices), PATCH_BATCH):
            checkpoint()
            output.flat[indices[start:start+PATCH_BATCH]] = values[start:start+PATCH_BATCH]
        checkpoint()
        return immutable_array(output)
    flat = array.reshape(-1)
    with BytesIO(backing) as stream:
        for start in range(0, array.size, PATCH_BATCH):
            checkpoint()
            stop = min(start + PATCH_BATCH, array.size)
            lo, hi = np.searchsorted(indices, (start, stop))
            if hi > lo:
                block = flat[start:stop].copy()
                block[indices[lo:hi] - start] = values[lo:hi]
                stream.seek(start * array.dtype.itemsize)
                stream.write(memoryview(block).cast("B"))
                del block
            if progress is not None:
                progress(stop / array.size)
        checkpoint()
        output = np.frombuffer(stream.getvalue(), dtype=array.dtype).reshape(array.shape)
    checkpoint()
    return output


@dataclass(frozen=True, eq=False)
class QuantitativeSnapshot:
    """Reference-counted lease; only the issuing owner constructs this record.

    owner_key identifies immutable storage within this process, not a file hash.
    Workers calculate a content hash separately. No callback into an owner is held.
    """
    owner_id: str
    revision: int
    values: np.ndarray
    affine: tuple[float, ...]
    anchor_id: str
    name: str
    creator: Attribution = LEGACY_ATTRIBUTION
    semantics: ValueSemantics = field(default_factory=ValueSemantics)
    last_edited_by: Attribution | None = None
    dicom_hu_conflict: str | None = None

    def __post_init__(self):
        if not isinstance(self.semantics, ValueSemantics) or not isinstance(self.creator, Attribution):
            raise ValueError("invalid_snapshot_metadata")
        if self.last_edited_by is not None and not isinstance(self.last_edited_by, Attribution):
            raise ValueError("invalid_snapshot_editor")
        if not is_immutable(self.values):
            raise ValueError("quantitative_storage_not_immutable")
        # Isolate ndarray shape/dtype metadata as well as immutable pixel bytes.
        object.__setattr__(self, "values", self.values.view())

    @property
    def storage_key(self):
        return id(immutable_backing(self.values))

    @property
    def pinned_bytes(self):
        return len(immutable_backing(self.values))

    @property
    def owner_key(self):
        return (self.owner_id, self.revision, id(immutable_backing(self.values)), self.values.shape,
                self.values.dtype.str, self.affine, self.anchor_id, self.semantics)
