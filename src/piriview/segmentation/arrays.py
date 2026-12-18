"""Bounded label validation and lossless integer storage helpers."""
import numpy as np

CHUNK_VALUES = 1024 * 1024


def chunks(values, dtype=None):
    """Iterate in C order without flattening/copying a whole strided volume."""
    for start in range(0, values.size, CHUNK_VALUES):
        block = values.flat[start:start + CHUNK_VALUES]
        yield block if dtype is None else block.astype(dtype, copy=False)


def label_values(values):
    found = set()
    for block in chunks(values):
        if block.dtype.kind == 'f':
            if not np.isfinite(block).all():
                raise ValueError('Segmentation contains nonfinite values')
            rounded = np.rint(block)
            if np.any(np.abs(block) > 2**53 - 1) or not np.allclose(block, rounded, rtol=0, atol=1e-5):
                raise ValueError('Segmentation must contain integer labels; probability maps need explicit thresholding first')
            block = rounded
        elif block.dtype.kind not in 'biu':
            raise ValueError('Segmentation requires integer labels')
        if block.dtype.kind == 'u' and int(block.max()) > np.iinfo(np.int64).max:
            raise ValueError('Label values exceed signed 64-bit range')
        found.update(int(value) for value in np.unique(block) if value != 0)
        if len(found) > 4096:
            raise ValueError('More than 4096 labels; this may be an intensity image or probability map')
    return found


def label_dtype(labels):
    """Include declared empty labels so future painting cannot overflow."""
    low, high = min((0, *labels)), max((0, *labels))
    for kind in ('u1', 'u2', 'u4', 'i8') if low >= 0 else ('i1', 'i2', 'i4', 'i8'):
        dtype = np.dtype(kind)
        info = np.iinfo(dtype)
        if info.min <= low and high <= info.max:
            return dtype
    raise ValueError('Label values exceed signed 64-bit range')
