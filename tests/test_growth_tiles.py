"""Exact masks and sparse deltas captured from the pre-optimization 5bb6d002 grower."""
from dataclasses import replace
import hashlib

import numpy as np
import pytest

from piriview.segmentation import processing_memory
from piriview.segmentation.effects import LockField, calculate_effect
from piriview.segmentation.seed_preview import PreviewSeed
from piriview.segmentation.smart_seed import SmartSeedOptions
from test_volume_seeded_effects import request


def fixture(auto, compact, erase, connectivity, contacts, cap):
    shape = (29, 34, 49)
    z, y, x = np.ogrid[:shape[0], :shape[1], :shape[2]]
    left = ((x-13)/10)**2 + ((y-16)/9)**2 + ((z-14)/8)**2 < 1
    right = ((x-34)/11)**2 + ((y-16)/8)**2 + ((z-14)/7)**2 < 1
    bridge = (x > 13) & (x < 34) & ((z-14)**2 + (y-16)**2 < 6)
    target = left | right | bridge
    image = np.where(target, 49 + (x + y + z) % 3, -700.).astype(float)
    image[18, 15:17, 15:31] = np.nan
    field = np.zeros(shape, np.uint8)
    field[:, :, 25] = 7
    mapping = np.eye(4)
    mapping[0, 3] = 1.
    old = target.astype(np.int64) if erase else ((x + y + z) % 11 == 0).astype(np.int64)
    old[12, 15, 13] = 2
    first, second = (14, 16, 13), (14, 16, 34)
    options = SmartSeedOptions(auto, compact, sampling_diameter_mm=4. if auto else None,
                               seeds=(PreviewSeed(first, (48., 50.) if auto else None), PreviewSeed(second)))
    req = request(image, values=old, kind='seeded3d', seed=first, connectivity=connectivity,
                  min_contacts=contacts, max_volume_ml=cap, threshold=(47., 54.),
                  image_range=(1, 6, 26), erase=erase, locks=(LockField(field, mapping, (7,)),),
                  smart_seed=options)
    affine = np.array([[-.75, .125, 0., 3.], [0., 1., .25, 4.], [0., 0., 1.5, 5.], [0., 0., 0., 1.]])
    return replace(req, original=replace(req.original, affine=affine))


CASES = [
    (False, False, False, 6, 1, .7),
    (True, False, False, 26, 4, 4.),
    (False, True, False, 26, 5, 10.),
    (True, True, True, 6, 2, 10.),
    (False, False, True, 26, 12, 4.),
]


def fingerprint(result):
    digest = hashlib.sha256()
    for array in (result.values, result.indices, result.prepared_changes.before, result.prepared_changes.after):
        digest.update(array.astype('<i8', copy=False).tobytes())
    return len(result.indices), result.capped, digest.hexdigest()


GOLDENS = [
    (622, True, '9cebf5fe4fd18fb31e7956c528a7512aa1410ac34b41a18fb80f0db8c6f5e634'),
    (3555, True, '713c1acc912d9c5cf52589c1c3bcc99bc82d0cf4de3bbde46be7488dbad02daa'),
    (3835, False, '661cce7eba526f07f3b1bde9de1f39db9e650bb287d3a7a9cad851b8bbf5cc2d'),
    (2279, False, '34d607714df49ac751077436ca60b4fa3517eb36d2a3a5039bf97605024401e1'),
    (3555, True, '98e43e02698d3c43fbb18bc0fc1651211dfa0a05badb6af0d138401b2ee2330d'),
]


@pytest.mark.parametrize('case, expected', list(zip(CASES, GOLDENS, strict=True)))
def test_original_mask_and_undo_delta(case, expected):
    assert fingerprint(calculate_effect(fixture(*case))) == expected


def test_tile_allocation_refusal_keeps_source_immutable(monkeypatch):
    req = fixture(*CASES[0])
    source = req.original.values
    before = source.tobytes()
    monkeypatch.setattr(processing_memory, 'memory_budget', lambda: 1)
    with pytest.raises(ValueError, match='Seeded growth tiles'):
        calculate_effect(req)
    assert req.original.values.tobytes() == before and not source.flags.writeable
