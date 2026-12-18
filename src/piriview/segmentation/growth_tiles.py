"""Request-local eligibility and discovery state on lazily reached native-grid tiles."""
import numpy as np
from scipy import ndimage

from .effects import check_cancel, eligible_at
from .processing_memory import require_memory


# One padding cell lets the hot loop distinguish a neighbouring tile from a
# blocked or previously queued voxel without wrapping across rows or planes.
EDGE = 16
PITCH = EDGE + 2
CROSS_TILE = 2


def tile_offset(z, y, x):
    return (((z % EDGE + 1) * PITCH + y % EDGE + 1) * PITCH + x % EDGE + 1)


class GrowthTiles:
    def __init__(self, request, start, stop):
        self.request = request
        self.start = start
        self.stop = stop
        self.tiles = {}
        self.kernel = None
        if request.min_contacts > 1:
            rank = 1 if request.connectivity == 6 else 3
            self.kernel = ndimage.generate_binary_structure(3, rank).astype(np.uint8)
            self.kernel[1, 1, 1] = 0

    def at(self, z, y, x):
        key = (z // EDGE, y // EDGE, x // EDGE)
        tile = self.tiles.get(key)
        if tile is None:
            tile = self._build(key)
            self.tiles[key] = tile
        return tile

    def _build(self, key):
        check_cancel(self.request.cancel_event)
        if len(self.tiles) % 64 == 0:
            # Includes the next group of resident tiles and temporary mapped
            # coordinates, intensity samples and (when enabled) contact support.
            require_memory(64 * PITCH**3 + 512 * PITCH**3, 'Seeded growth tiles')
        base = tuple(k * EDGE for k in key)
        lo = tuple(max(a, b) for a, b in zip(base, self.start))
        hi = tuple(min(a + EDGE, b) for a, b in zip(base, self.stop))
        halo = int(self.kernel is not None)
        first = tuple(max(a - halo, b) for a, b in zip(lo, self.start))
        last = tuple(min(a + halo, b) for a, b in zip(hi, self.stop))
        # Source-linear IDs in the same z,y,x order as the original heap.
        z, y, x = np.ogrid[tuple(slice(a, b) for a, b in zip(first, last))]
        _, ny, nx = self.request.original.values.shape
        indices = (z.astype(np.int64, copy=False) * ny + y) * nx + x
        allowed = eligible_at(self.request, indices.ravel()).reshape(indices.shape)
        if self.kernel is not None:
            support = ndimage.convolve(allowed.view(np.uint8), self.kernel, mode='constant', cval=0)
            allowed &= support >= self.request.min_contacts
        state = np.zeros((PITCH, PITCH, PITCH), np.uint8)
        state[[0, -1], :, :] = CROSS_TILE
        state[:, [0, -1], :] = CROSS_TILE
        state[:, :, [0, -1]] = CROSS_TILE
        interior = tuple(slice(a - b + 1, c - b + 1) for a, b, c in zip(lo, base, hi))
        crop = tuple(slice(a - b, c - b) for a, b, c in zip(lo, first, hi))
        state[interior] = allowed[crop]
        return bytearray(state)
