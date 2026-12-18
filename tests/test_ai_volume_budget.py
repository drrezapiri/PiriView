"""Metadata-only boundary checks, including plans that are unsafe to allocate."""
import pytest

from piriview.ai.runtime.model_worker import (
    LOGIT_BYTES, MIB, SCALAR_BYTES, check_prediction_memory, check_score_bytes, check_volume_bytes,
)
from piriview.core.prediction_provenance import MAX_PREDICTION_VOXELS

OLD_LIMIT = 134_217_728
REFERENCE = 517 * 512 * 512


@pytest.mark.parametrize("voxels", [OLD_LIMIT - 1, OLD_LIMIT, OLD_LIMIT + 1, REFERENCE])
def test_input_preprocessing_and_restoration_accept_full_grid(voxels):
    check_volume_bytes(voxels, 4 * voxels)
    check_prediction_memory(voxels, 4 * voxels, voxels, 3, 12 * 1024**3)


def test_stored_and_promoted_limits_are_independent():
    assert MAX_PREDICTION_VOXELS * 4 == SCALAR_BYTES
    with pytest.raises(ValueError, match='stored'):
        check_volume_bytes(REFERENCE, REFERENCE * 8)
    with pytest.raises(ValueError, match='float32'):
        check_volume_bytes(MAX_PREDICTION_VOXELS + 1, MAX_PREDICTION_VOXELS + 1)


def test_target_spacing_and_native_restoration_are_separately_bounded():
    with pytest.raises(ValueError, match='preprocessing'):
        check_score_bytes(REFERENCE, MAX_PREDICTION_VOXELS + 1, 2)
    limit = LOGIT_BYTES // (4 * 4)
    check_score_bytes(limit, limit, 4)
    for native, projected in ((limit + 1, limit), (limit, limit + 1)):
        with pytest.raises(ValueError, match='4 labels.*2048 MiB'):
            check_score_bytes(native, projected, 4)


def test_host_budget_applies_to_cpu_and_cuda_accumulation():
    with pytest.raises(ValueError, match='current safe budget is 768 MiB.*CPU and CUDA'):
        check_prediction_memory(REFERENCE, REFERENCE * 4, REFERENCE, 3, 1024 * MIB)
