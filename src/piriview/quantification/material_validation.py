"""Local reference comparison, without calibration inference or image ownership.

Differences are candidate minus reference on their supplied numerical scales.
The fitted candidate = slope * reference + offset relation is descriptive only.
No function writes calibration, transforms source values or establishes anatomy.
"""
from dataclasses import dataclass
import math
import numpy as np

from .engine import same_grid
from .models import CalculationCancelled, Grid


class ReferenceComparisonError(ValueError):
    """Controlled technical code, safe to report without input names or paths."""


def _check(cancel):
    if cancel and cancel():
        raise CalculationCancelled('Reference comparison cancelled')


@dataclass
class _Moments:
    count: int = 0
    mean: float = 0.
    m2: float = 0.

    def add(self, values):
        n = len(values)
        if not n:
            return
        mean = float(np.mean(values))
        delta = mean - self.mean
        total = self.count + n
        centred = values - mean
        self.m2 += float(centred @ centred) + delta * delta * self.count * n / total
        self.mean += delta * n / total
        self.count = total


def compare_chunks(chunks, *, cancel=None, max_pairs=128*1024**2):
    """Reduce bounded matched 1D chunks. No raw pairs are retained in the result."""
    candidate, reference, difference = _Moments(), _Moments(), _Moments()
    positions = bad_candidate = bad_reference = 0
    cross = absolute_sum = squared_sum = 0.
    with np.errstate(over='ignore', invalid='ignore'):
        for left, right in chunks:
            _check(cancel)
            left, right = np.asarray(left), np.asarray(right)
            if (left.ndim != 1 or right.shape != left.shape or left.size > 262144
                    or left.dtype.kind not in 'iuf' or right.dtype.kind not in 'iuf'):
                raise ReferenceComparisonError('invalid_pair_chunk')
            positions += left.size
            if positions > max_pairs:
                raise ReferenceComparisonError('comparison_resource_limit')
            for values in (left, right):
                if values.dtype.kind in 'iu' and values.size and (
                        int(values.min()) < -(2**53) or int(values.max()) > 2**53):
                    raise ReferenceComparisonError('numeric_precision_unsupported')
            finite_left, finite_right = np.isfinite(left), np.isfinite(right)
            bad_candidate += int((~finite_left).sum())
            bad_reference += int((~finite_right).sum())
            finite = finite_left & finite_right
            x, y = left[finite].astype(np.float64), right[finite].astype(np.float64)
            n = len(x)
            if not n:
                continue
            dx, dy = float(x.mean()) - candidate.mean, float(y.mean()) - reference.mean
            cross += float((x-x.mean()) @ (y-y.mean())) + dx*dy*candidate.count*n/(candidate.count+n)
            candidate.add(x)
            reference.add(y)
            delta = x-y
            difference.add(delta)
            absolute_sum += float(np.abs(delta).sum())
            squared_sum += float(delta @ delta)
            if not all(math.isfinite(v) for v in (candidate.mean, candidate.m2, reference.mean,
                    reference.m2, difference.mean, difference.m2, cross, absolute_sum, squared_sum)):
                raise ReferenceComparisonError('numeric_overflow')
            _check(cancel)
    _check(cancel)
    n = candidate.count
    slope = cross/reference.m2 if n > 1 and reference.m2 > 0 else None
    sd = math.sqrt(max(0., difference.m2)/(n-1)) if n > 1 else None
    correlation = (max(-1., min(1., cross/math.sqrt(candidate.m2)/math.sqrt(reference.m2)))
                   if n > 1 and candidate.m2 > 0 and reference.m2 > 0 else None)
    result = dict(method='paired_float64_moments_v1', region_pairs=int(positions), included_pairs=n,
        excluded_nonfinite_pairs=int(positions-n), candidate_nonfinite=bad_candidate,
        reference_nonfinite=bad_reference, status='ok' if n else 'no_finite_pairs',
        candidate_mean=candidate.mean if n else None, reference_mean=reference.mean if n else None,
        mean_difference=difference.mean if n else None, systematic_bias=difference.mean if n else None,
        mae=absolute_sum/n if n else None, rmse=math.sqrt(squared_sum/n) if n else None,
        difference_sd_sample=sd, agreement_limits_mean_plus_minus_1_96_sd=(
            [difference.mean-1.96*sd, difference.mean+1.96*sd] if sd is not None else None),
        pearson_r=correlation, reference_to_candidate_slope=slope,
        reference_to_candidate_offset=candidate.mean-slope*reference.mean if slope is not None else None,
        difference_direction='candidate minus reference', quantitative_calibration_validated=False,
        interpretation='Numerical scales may differ. Fit and agreement summaries do not validate physical units or clinical use.')
    numbers = [v for value in result.values() for v in (value if isinstance(value, list) else [value])]
    if any(isinstance(v, float) and not math.isfinite(v) for v in numbers):
        raise ReferenceComparisonError('numeric_overflow')
    return result


def compare_volumes(candidate, reference, candidate_grid, reference_grid, *, labels=None,
                    label_grid=None, label_value=1, chunk_positions=65536, cancel=None):
    """Exact corresponding native voxels only; reject a need for resampling.

    The caller must independently confirm physical/anatomical correspondence.
    Matching affines alone do not prove a shared patient or acquisition.
    """
    if (type(candidate_grid) is not Grid or type(reference_grid) is not Grid
            or not same_grid(candidate_grid, reference_grid)
            or tuple(candidate.shape) != candidate_grid.shape_zyx
            or tuple(reference.shape) != reference_grid.shape_zyx):
        raise ReferenceComparisonError('reference_grid_mismatch')
    if type(chunk_positions) is not int or not 1 <= chunk_positions <= 262144:
        raise ReferenceComparisonError('invalid_chunk_limit')
    if candidate.size > 128*1024**2:
        raise ReferenceComparisonError('comparison_resource_limit')
    if labels is not None and (type(label_grid) is not Grid or not same_grid(candidate_grid, label_grid)
            or labels.shape != candidate.shape or labels.dtype.kind not in 'biu'
            or type(label_value) is not int or label_value < 0):
        raise ReferenceComparisonError('mask_grid_or_label_invalid')
    def chunks():
        for start in range(0, candidate.size, chunk_positions):
            _check(cancel)
            stop = min(candidate.size, start+chunk_positions)
            left, right = candidate.flat[start:stop], reference.flat[start:stop]
            if labels is not None:
                selected = labels.flat[start:stop] == label_value
                left, right = left[selected], right[selected]
            yield left, right
    result = compare_chunks(chunks(), cancel=cancel)
    result['geometry'] = dict(method='matched_native_voxel_centres_no_resampling',
        shape_zyx=candidate_grid.shape_zyx, coordinate_frame='LPS mm',
        maximum_corner_or_step_discrepancy_tolerance_mm=1e-4,
        spacing_xyz_mm=tuple(float(v) for v in np.linalg.norm(candidate_grid.matrix[:3, :3], axis=0)),
        masked=labels is not None, outside_region_positions=int(candidate.size-result['region_pairs']),
        region_volume_mm3=result['region_pairs']*abs(float(np.linalg.det(candidate_grid.matrix[:3, :3]))))
    return result
