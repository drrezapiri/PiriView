"""Versioned segmentation comparisons under the Statistics result owner."""
from dataclasses import asdict, dataclass
from datetime import datetime
from hashlib import sha256
from uuid import uuid4
import re
import unicodedata

import numpy as np

from piriview import __version__
from piriview.core.provenance import Attribution, attribution_from_dict, utc_now_iso
from piriview.quantification.models import Grid, CalculationCancelled, CalculationError, Limits
from piriview.quantification.runs import canonical_bytes, digest
from piriview.imaging.transforms import RigidTransform
from piriview.quantification.comparison_geometry import SURFACE_METRICS, SURFACE_METHOD

METHOD_VERSION = '1'
SUGGESTION_VERSION = 'semantic_name_v1'
METRICS = ('dice', 'iou', 'precision', 'recall', 'tp_count', 'fp_count', 'fn_count')
_AFFIXES = {'ai', 'pred', 'prediction', 'manual', 'reference'}


def _tolerance(value):
    if type(value) not in (float, int) or not np.isfinite(value) or not 0 <= value <= 1000:
        raise ValueError('Surface Dice tolerance must be a finite value from 0 to 1000 mm')


def _legacy_pairs(record):
    """Preserve the exact schema-4 / comparison:1 field sets and digests."""
    for pair in record:
        pair.pop('tolerance_mm', None)
    return record


def normalize_label_name(name):
    """Only remove explicit non-semantic end tokens; preserve laterality."""
    if type(name) is not str or not name.strip():
        raise ValueError('Invalid comparison label name')
    tokens = re.findall(r'[a-z0-9]+', unicodedata.normalize('NFKC', name).casefold())
    while len(tokens) > 1 and tokens[0] in _AFFIXES:
        tokens.pop(0)
    while len(tokens) > 1 and tokens[-1] in _AFFIXES:
        tokens.pop()
    return ''.join(tokens)


def suggest_pairs(reference_labels, comparison_labels):
    """Return unique one-to-one exact-normalized suggestions; ambiguity is manual."""
    refs, candidates = {}, {}
    for label in reference_labels:
        refs.setdefault(normalize_label_name(label.name), []).append(label)
    for label in comparison_labels:
        candidates.setdefault(normalize_label_name(label.name), []).append(label)
    return {ref.value: candidates[key][0].value for key, rows in refs.items()
            if len(rows) == 1 and len(candidates.get(key, ())) == 1 for ref in rows}


@dataclass(frozen=True)
class LabelPair:
    reference_name: str
    reference_value: int
    comparison_name: str
    comparison_value: int
    tolerance_mm: float | None = None

    def __post_init__(self):
        if self.tolerance_mm is not None:
            _tolerance(self.tolerance_mm)
        for name in (self.reference_name, self.comparison_name):
            if type(name) is not str or not name.strip() or len(name) > 256 or '\x00' in name:
                raise ValueError('Invalid comparison label name')
        for value in (self.reference_value, self.comparison_value):
            if type(value) is not int or value == 0 or not -(2**63) <= value < 2**64:
                raise ValueError('Invalid comparison label value')


@dataclass(frozen=True)
class CaseComparison:
    case_id: str
    reference_id: str
    comparison_id: str
    pairs: tuple[LabelPair, ...]

    def __post_init__(self):
        from piriview.batch.models import identity
        identity(self.case_id)
        if (type(self.reference_id) is not str or type(self.comparison_id) is not str
                or not self.reference_id or not self.comparison_id or self.reference_id == self.comparison_id
                or len(self.reference_id) > 1024 or len(self.comparison_id) > 1024
                or type(self.pairs) is not tuple or not 1 <= len(self.pairs) <= 128
                or any(not isinstance(p, LabelPair) for p in self.pairs)
                or len({(p.reference_value,p.comparison_value) for p in self.pairs}) != len(self.pairs)):
            raise ValueError('Choose distinct masks and distinct label pairs')


@dataclass(frozen=True)
class ComparisonPlan:
    case_selections: tuple[CaseComparison, ...]
    suggestion_version: str = SUGGESTION_VERSION
    analysis_type: str = 'segmentation_comparison'
    surface_tolerance_mm: float | None = None  # None is the historical overlap-only plan.

    cohort_options: object | None = None

    def __post_init__(self):
        if self.cohort_options is not None:
            from .comparison_cohort import CohortOptions
            if type(self.cohort_options) is not CohortOptions or self.surface_tolerance_mm is None:
                raise ValueError('Cohort summaries require physical comparison options')
            self.cohort_options.validate_selections(self.case_selections)
        if (self.analysis_type != 'segmentation_comparison' or self.suggestion_version != SUGGESTION_VERSION
                or type(self.case_selections) is not tuple or not 1 <= len(self.case_selections) <= 128
                or any(not isinstance(c, CaseComparison) for c in self.case_selections)
                or len({c.case_id for c in self.case_selections}) != len(self.case_selections)):
            raise ValueError('Invalid saved comparison plan')
        if self.surface_tolerance_mm is not None:
            _tolerance(self.surface_tolerance_mm)
        elif any(p.tolerance_mm is not None for c in self.case_selections for p in c.pairs):
            raise ValueError('A pair tolerance requires a physical comparison plan')

    def to_record(self):
        record = asdict(self)
        if self.cohort_options is None:record.pop('cohort_options')
        if self.surface_tolerance_mm is None:
            record.pop('surface_tolerance_mm')
            for case in record['case_selections']:
                _legacy_pairs(case['pairs'])
        return record

    @classmethod
    def from_record(cls, value):
        base = {'case_selections', 'suggestion_version', 'analysis_type'}
        if type(value) is not dict or set(value) not in (base, base | {'surface_tolerance_mm'}, base | {'surface_tolerance_mm','cohort_options'}):
            raise ValueError('Invalid saved comparison plan')
        physical = 'surface_tolerance_mm' in value
        if physical:
            _tolerance(value['surface_tolerance_mm'])
        rows = value['case_selections']
        if type(rows) not in (tuple, list) or not 1 <= len(rows) <= 128:
            raise ValueError('Invalid comparison case list')
        selections = []
        for row in rows:
            if type(row) is not dict or set(row) != {'case_id', 'reference_id', 'comparison_id', 'pairs'}:
                raise ValueError('Invalid comparison case selection')
            pairs = row['pairs']
            if type(pairs) not in (list, tuple) or not 1 <= len(pairs) <= 128:
                raise ValueError('Invalid label pairs')
            parsed = []
            for pair in pairs:
                expected = set(LabelPair.__dataclass_fields__) - (set() if physical else {'tolerance_mm'})
                if type(pair) is not dict or set(pair) != expected:
                    raise ValueError('Invalid label pair')
                parsed.append(LabelPair(**pair))
            selections.append(CaseComparison(row['case_id'], row['reference_id'],
                                             row['comparison_id'], tuple(parsed)))
        from .comparison_cohort import CohortOptions
        options=CohortOptions.from_record(value['cohort_options']) if 'cohort_options' in value else None
        return cls(tuple(selections), value['suggestion_version'], value['analysis_type'],
                   value.get('surface_tolerance_mm'),options)


def validate_selection(outline, selection):
    return _validate_maps(outline.segmentations, selection)


def _validate_maps(segmentations, selection):
    maps = {s.segmentation_id: s for s in segmentations}
    if len(maps) != len(segmentations) or not {selection.reference_id, selection.comparison_id} <= maps.keys():
        raise ValueError('Selected comparison segmentation is missing or ambiguous')
    for item, side in ((maps[selection.reference_id], 'reference'),
                       (maps[selection.comparison_id], 'comparison')):
        labels = {(label.name, label.value) for label in item.labels}
        if len(labels) != len(item.labels):
            raise ValueError('Duplicate saved comparison label')
        for pair in selection.pairs:
            if (getattr(pair, side+'_name'), getattr(pair, side+'_value')) not in labels:
                raise ValueError('Saved '+side+' label identity changed')


@dataclass(frozen=True)
class SegmentationEvidence:
    segmentation_id: str
    name: str
    revision: int
    grid: Grid
    content_sha256: str

    def __post_init__(self):
        if (type(self.segmentation_id) is not str or not self.segmentation_id or
                type(self.name) is not str or not self.name or
                type(self.revision) is not int or self.revision < 0 or
                not isinstance(self.grid, Grid) or type(self.content_sha256) is not str or
                not re.fullmatch('[0-9a-f]{64}', self.content_sha256)):
            raise ValueError('Invalid saved segmentation evidence')


@dataclass(frozen=True)
class ComparisonMetric:
    metric_id: str
    method_version: str
    value: int | float | None
    unit: str
    status: str = 'ok'
    reason: str | None = None

    def __post_init__(self):
        if self.metric_id not in (*METRICS, *SURFACE_METRICS) or self.method_version != METHOD_VERSION:
            raise ValueError('Unsupported comparison metric')
        if self.unit != ('voxel' if self.metric_id.endswith('_count') else 'mm' if self.metric_id.endswith('_mm') else '1'):
            raise ValueError('Invalid comparison metric unit')
        if self.status == 'ok':
            if self.reason is not None or type(self.value) not in (float, int) or not np.isfinite(self.value):
                raise ValueError('Invalid comparison metric value')
            if self.metric_id.endswith('_count') and (type(self.value) is not int or self.value < 0):
                raise ValueError('Invalid comparison count')
            if self.value < 0 or (self.unit == '1' and self.value > 1):
                raise ValueError('Invalid comparison metric range')
        elif self.status != 'unavailable' or self.value is not None or self.reason not in (
                'empty_denominator', 'spatial_relationship_not_validated', 'resource_limit',
                'both_empty_no_surfaces', 'one_surface_absent', 'numeric_overflow'):
            raise ValueError('Invalid comparison unavailable reason')


@dataclass(frozen=True)
class ComparisonPairResult:
    pair: LabelPair
    status: str
    metrics: tuple[ComparisonMetric, ...]
    surface_tolerance_mm: float | None = None

    def __post_init__(self):
        if (not isinstance(self.pair, LabelPair) or self.status not in
                ('both_empty_agreement', 'reference_only', 'comparison_only', 'both_present', 'unavailable')
                or type(self.metrics) is not tuple):
            raise ValueError('Invalid comparison pair result')
        if any(not isinstance(metric, ComparisonMetric) for metric in self.metrics):
            raise ValueError('Invalid comparison metrics')
        physical = self.surface_tolerance_mm is not None
        if physical:
            _tolerance(self.surface_tolerance_mm)
        expected = (*METRICS, *SURFACE_METRICS) if physical else METRICS
        if tuple(m.metric_id for m in self.metrics) != expected:
            raise ValueError('Invalid comparison metric order')
        overlap = self.metrics[:len(METRICS)]
        if self.status == 'unavailable':
            if not physical or any(m.status != 'unavailable' for m in overlap):
                raise ValueError('Invalid unavailable comparison')
        elif (self.status,overlap)!=_pair_metrics(*(metric.value for metric in overlap[-3:])):
            raise ValueError('Comparison metrics do not match their exact counts')


@dataclass(frozen=True)
class ComparisonGeometry:
    reference_anchor: str
    comparison_anchor: str
    basis: str
    rotation: tuple
    translation: tuple
    sampling_policy: str
    alignment_revision: int
    reason: str | None = None
    mapping_version: str = 'coordinate_mapping_v1'
    comparison_lattice: str = 'reference_native'
    surface_method: str = SURFACE_METHOD
    numeric_backend: str = 'numpy:' + np.__version__
    mapping_id: str = ''

    def __post_init__(self):
        if (any(type(s) is not str or not s or len(s) > 1024
                for s in (self.reference_anchor, self.comparison_anchor, self.basis))
                or self.mapping_version != 'coordinate_mapping_v1'
                or self.comparison_lattice != 'reference_native' or self.surface_method != SURFACE_METHOD
                or self.sampling_policy not in ('native_exact', 'nearest_cell_v1', 'unavailable')
                or type(self.alignment_revision) is not int or self.alignment_revision < 0
                or type(self.numeric_backend) is not str or not self.numeric_backend.startswith('numpy:')
                or len(self.numeric_backend) > 128
                or type(self.rotation) is not tuple or type(self.translation) is not tuple):
            raise ValueError('Invalid comparison geometry')
        if self.reason is None:
            RigidTransform(self.rotation, self.translation)
            if self.sampling_policy == 'unavailable':
                raise ValueError('Missing comparison mapping reason')
        elif (self.reason != 'spatial_relationship_not_validated' or self.rotation or self.translation
              or self.sampling_policy != 'unavailable'):
            raise ValueError('Invalid unavailable comparison mapping')
        record = asdict(self)
        claimed = record.pop('mapping_id')
        identity = digest(record)
        if claimed and claimed != identity:
            raise ValueError('Comparison mapping identity mismatch')
        object.__setattr__(self, 'mapping_id', identity)

    @property
    def transform(self):
        return None if self.reason else RigidTransform(self.rotation, self.translation)


@dataclass(frozen=True)
class ComparisonResult:
    run_id: str
    case_id: str
    checkpoint_sha256: str
    reference: SegmentationEvidence
    comparison: SegmentationEvidence
    pairs: tuple[ComparisonPairResult, ...]
    analysis_user: Attribution
    started_at: str
    finished_at: str
    software_version: str
    suggestion_version: str = SUGGESTION_VERSION
    schema_version: str = 'comparison:1'
    geometry: ComparisonGeometry | None = None
    surface_tolerance_mm: float | None = None

    def __post_init__(self):
        from piriview.batch.models import identity
        identity(self.case_id)
        physical = self.schema_version == 'comparison:2'
        if (self.schema_version not in ('comparison:1', 'comparison:2') or self.suggestion_version != SUGGESTION_VERSION
                or type(self.pairs) is not tuple or not 1 <= len(self.pairs) <= 128
                or any(not isinstance(p, ComparisonPairResult) for p in self.pairs)
                or not isinstance(self.analysis_user, Attribution)
                or not isinstance(self.reference, SegmentationEvidence)
                or not isinstance(self.comparison, SegmentationEvidence)
                or self.reference.segmentation_id == self.comparison.segmentation_id
                or (not physical and self.reference.grid != self.comparison.grid)
                or len({(p.pair.reference_value,p.pair.comparison_value) for p in self.pairs})!=len(self.pairs)
                or type(self.checkpoint_sha256) is not str or
                not re.fullmatch('[0-9a-f]{64}', self.checkpoint_sha256) or
                type(self.run_id) is not str or not self.run_id.startswith('run:') or
                type(self.software_version) is not str or not self.software_version):
            raise ValueError('Invalid comparison result')
        if physical:
            _tolerance(self.surface_tolerance_mm)
            if not isinstance(self.geometry, ComparisonGeometry):
                raise ValueError('Physical comparison needs recorded geometry')
            if self.geometry.sampling_policy == 'native_exact' and (
                    self.reference.grid != self.comparison.grid or self.geometry.transform != RigidTransform()):
                raise ValueError('Invalid native comparison lattice')
            for pair in self.pairs:
                expected = pair.pair.tolerance_mm if pair.pair.tolerance_mm is not None else self.surface_tolerance_mm
                if pair.surface_tolerance_mm != expected:
                    raise ValueError('Pair tolerance differs from the recorded request')
                if self.geometry.reason and any(m.reason != self.geometry.reason for m in pair.metrics):
                    raise ValueError('Unavailable relationship cannot contain calculated metrics')
        elif (self.geometry is not None or self.surface_tolerance_mm is not None
              or any(p.surface_tolerance_mm is not None or p.pair.tolerance_mm is not None for p in self.pairs)):
            raise ValueError('Historical comparisons cannot contain physical metrics')
        for timestamp in (self.started_at,self.finished_at):
            if type(timestamp) is not str or len(timestamp)>64:
                raise ValueError('Invalid comparison calculation time')
            try:value=datetime.fromisoformat(timestamp.replace('Z','+00:00'))
            except ValueError as error:raise ValueError('Invalid comparison calculation time') from error
            if value.tzinfo is None:raise ValueError('Invalid comparison calculation time')

    @property
    def result_digest(self):
        return digest(self._record())

    def _record(self):
        record = asdict(self)
        if self.schema_version == 'comparison:1':
            record.pop('geometry'); record.pop('surface_tolerance_mm')
            for pair in record['pairs']:
                pair.pop('surface_tolerance_mm')
                _legacy_pairs([pair['pair']])
        return record

    def to_dict(self):
        return dict(self._record(), result_digest=self.result_digest)

    @property
    def metrics(self):
        return tuple(metric for pair in self.pairs for metric in pair.metrics)


def decode_comparison_result(payload):
    physical = isinstance(payload, dict) and payload.get('schema_version') == 'comparison:2'
    expected = set(ComparisonResult.__dataclass_fields__) | {'result_digest'}
    if not physical:
        expected -= {'geometry', 'surface_tolerance_mm'}
    if type(payload) is not dict or set(payload) != expected:
        raise ValueError('Invalid comparison result fields')
    def exact(row, cls, omitted=()):
        if type(row) is not dict or set(row) != set(cls.__dataclass_fields__) - set(omitted):
            raise ValueError('Invalid comparison result record')
        return row
    try:
        fields = dict(payload)
        claimed = fields.pop('result_digest')
        for side in ('reference', 'comparison'):
            row = exact(fields[side], SegmentationEvidence)
            grid = Grid(**{k: tuple(v) for k,v in exact(row['grid'],Grid).items()})
            fields[side] = SegmentationEvidence(**{**row, 'grid': grid})
        pairs = []
        for p in fields['pairs']:
            exact(p, ComparisonPairResult, () if physical else ('surface_tolerance_mm',))
            pair = LabelPair(**exact(p['pair'], LabelPair, () if physical else ('tolerance_mm',)))
            pairs.append(ComparisonPairResult(pair, p['status'],
                tuple(ComparisonMetric(**exact(m,ComparisonMetric)) for m in p['metrics']),
                p.get('surface_tolerance_mm')))
        fields['pairs'] = tuple(pairs)
        if physical:
            g = exact(fields['geometry'], ComparisonGeometry)
            fields['geometry'] = ComparisonGeometry(**{**g, 'rotation': tuple(g['rotation']),
                                                        'translation': tuple(g['translation'])})
        fields['analysis_user'] = attribution_from_dict(fields['analysis_user'])
        result = ComparisonResult(**fields)
        if result.result_digest != claimed:
            raise ValueError('Comparison result digest mismatch')
        return result
    except (KeyError, TypeError, AttributeError, OverflowError) as error:
        raise ValueError('Malformed comparison result') from error


def _evidence(item, revision, cancel=None, chunk_positions=262144):
    grid = Grid(tuple(int(v) for v in item.values.shape), tuple(float(v) for v in item.affine.flat))
    sha = sha256(canonical_bytes((item.segmentation_id, item.name, grid.shape_zyx,
                                  grid.affine_xyz_to_lps_mm, tuple((l.name,l.value) for l in item.labels))))
    for block in np.nditer(item.values, flags=['external_loop','buffered'], op_flags=['readonly'],
                           order='C', buffersize=chunk_positions):
        if cancel is not None and cancel.is_set():raise CalculationCancelled()
        sha.update(block.tobytes())
    return SegmentationEvidence(item.segmentation_id, item.name, revision, grid, sha.hexdigest())


def _pair_metrics(tp, fp, fn):
    ref, predicted = tp+fn, tp+fp
    if not ref and not predicted:
        status, dice, iou = 'both_empty_agreement', 1.0, 1.0
    else:
        status = 'reference_only' if ref and not predicted else 'comparison_only' if predicted and not ref else 'both_present'
        dice = 2*tp/(2*tp+fp+fn)
        iou = tp/(tp+fp+fn)
    values = (dice, iou, tp/predicted if predicted else None, tp/ref if ref else None, tp, fp, fn)
    metrics = tuple(ComparisonMetric(metric, METHOD_VERSION, value,
        'voxel' if metric.endswith('_count') else '1', 'ok' if value is not None else 'unavailable',
        None if value is not None else 'empty_denominator') for metric,value in zip(METRICS,values))
    return status, metrics


def _calculate_legacy_comparison(prepared, case, selection, user, cancel=None, progress=None):
    """Compare saved original label arrays in bounded chunks; never infer registration."""
    _validate_maps(prepared.segmentation.maps(), selection)
    reference = prepared.segmentation.get(selection.reference_id)
    comparison = prepared.segmentation.get(selection.comparison_id)
    started = utc_now_iso()
    if (reference.values.size>128*1024**2 or comparison.values.size>128*1024**2
            or reference.values.dtype.kind not in 'iu' or comparison.values.dtype.kind not in 'iu'):
        raise ValueError('Comparison requires integer masks within the 128 million voxel limit')
    if reference.values.shape!=comparison.values.shape or not np.array_equal(reference.affine, comparison.affine):
        raise ValueError('This historical comparison method requires same-grid geometry; start a new physical comparison run')
    re, co = (_evidence(reference, prepared.segmentation.revision, cancel),
              _evidence(comparison, prepared.segmentation.revision, cancel))
    if re.grid != co.grid:
        raise ValueError('This historical comparison method requires same-grid geometry; start a new physical comparison run')
    rows = []
    for index, pair in enumerate(selection.pairs):
        tp=fp=fn=0
        both = np.nditer([reference.values, comparison.values], flags=['external_loop','buffered'],
                        op_flags=[['readonly'],['readonly']], order='C', buffersize=262144)
        for left,right in both:
            if cancel is not None and cancel.is_set(): raise CalculationCancelled()
            r = left == pair.reference_value
            c = right == pair.comparison_value
            tp += int(np.count_nonzero(r & c))
            fp += int(np.count_nonzero(~r & c))
            fn += int(np.count_nonzero(r & ~c))
        status, metrics = _pair_metrics(tp,fp,fn)
        rows.append(ComparisonPairResult(pair,status,metrics))
        if progress: progress((index+1)/len(selection.pairs))
    return ComparisonResult('run:'+uuid4().hex, case.case_id, case.current.sha256,
        re, co, tuple(rows), Attribution.capture(user), started, utc_now_iso(), __version__)


def _comparison_geometry(prepared, reference, comparison, same_grid):
    """Consume saved mask anchors and the imaging-owned exact-pair mapping only."""
    from piriview.segmentation.service import SegmentationService
    from piriview.imaging.coordinate_mapping import CoordinateMapping
    from piriview.batch.geometry import saved_geometry_ready
    ref_anchor, comp_anchor = reference.target_dataset_id, comparison.target_dataset_id
    mapping = CoordinateMapping(None, 'Pending: segmentation geometry needs review')
    approved = True
    for item in (reference, comparison):
        provenance = item.geometry_provenance
        if provenance is not None:
            try:
                approved &= saved_geometry_ready(provenance)
            except ValueError:
                approved = False
    if approved:
        mapping = SegmentationService.mapping(comparison, ref_anchor,
                                              prepared.imaging.image_coordinate_mapping)
    transform = mapping.transform
    # Exact equality avoids suppressing a small but explicitly recorded transform.
    policy = ('unavailable' if transform is None else 'native_exact'
              if same_grid and transform == RigidTransform() else 'nearest_cell_v1')
    return ComparisonGeometry(ref_anchor, comp_anchor, mapping.description,
        () if transform is None else transform.rotation,
        () if transform is None else transform.translation, policy,
        prepared.imaging.alignment_revision,
        'spatial_relationship_not_validated' if transform is None else None)


def _unavailable_metrics(keys, reason):
    return tuple(ComparisonMetric(k, METHOD_VERSION, None,
        'voxel' if k.endswith('_count') else 'mm' if k.endswith('_mm') else '1',
        'unavailable', reason) for k in keys)


def calculate_comparison(prepared, case, selection, user, cancel=None, progress=None,
                         *, surface_tolerance_mm=None, limits=Limits()):
    """Physical v2 requires an explicit tolerance; omitted = frozen COMP-A path."""
    if surface_tolerance_mm is None:
        if any(p.tolerance_mm is not None for p in selection.pairs):
            raise ValueError('Surface comparison requires a run-level tolerance')
        return _calculate_legacy_comparison(prepared, case, selection, user, cancel, progress)
    _tolerance(surface_tolerance_mm)
    from .comparison_geometry import surface_metrics
    from .dimensions import _check
    from .spatial import points_for, nearest_label_samples
    check = None if cancel is None else cancel.is_set
    _check(check)
    _validate_maps(prepared.segmentation.maps(), selection)
    reference = prepared.segmentation.get(selection.reference_id)
    comparison = prepared.segmentation.get(selection.comparison_id)
    started = utc_now_iso()
    if any(item.values.dtype.kind not in 'iu' for item in (reference, comparison)):
        raise ValueError('Comparison requires integer masks')
    hash_chunk = min(limits.chunk_positions, max(1, limits.max_work_bytes // 32))
    re, co = (_evidence(reference, prepared.segmentation.revision, cancel, hash_chunk),
              _evidence(comparison, prepared.segmentation.revision, cancel, hash_chunk))
    geometry = _comparison_geometry(prepared, reference, comparison, re.grid == co.grid)
    size = reference.values.size
    chunk = min(limits.chunk_positions, size)
    limited = (max(size, comparison.values.size) > limits.max_positions
               or reference.values.nbytes + comparison.values.nbytes > limits.max_input_bytes
               or chunk * 384 + 2 * 1024**2 > limits.max_work_bytes)
    rows = []
    for index, pair in enumerate(selection.pairs):
        _check(check)
        tolerance = surface_tolerance_mm if pair.tolerance_mm is None else pair.tolerance_mm
        reason = geometry.reason or ('resource_limit' if limited else None)
        if reason:
            rows.append(ComparisonPairResult(pair, 'unavailable',
                _unavailable_metrics((*METRICS, *SURFACE_METRICS), reason), tolerance))
        else:
            tp = fp = fn = 0
            left = right = r = c = points = None
            try:
                for start in range(0, size, chunk):
                    _check(check)
                    stop = min(size, start + chunk)
                    left = reference.values.flat[start:stop]
                    if geometry.sampling_policy == 'native_exact':
                        right = comparison.values.flat[start:stop]
                    else:
                        points = geometry.transform.inverse().points(points_for(re.grid, np.arange(start, stop)))
                        right = nearest_label_samples(comparison.values, co.grid, points)
                    r, c = left == pair.reference_value, right == pair.comparison_value
                    tp += int(np.count_nonzero(r & c))
                    fp += int(np.count_nonzero(~r & c))
                    fn += int(np.count_nonzero(r & ~c))
                status, metrics = _pair_metrics(tp, fp, fn)
            except (CalculationError, MemoryError) as error:
                status = 'unavailable'
                metrics = _unavailable_metrics(METRICS, getattr(error, 'reason', 'resource_limit'))
            finally:
                # Also release partial allocations on failure before surface work.
                del left, right, r, c, points
            values, missing = surface_metrics(reference, comparison, pair.reference_value,
                pair.comparison_value, geometry.transform, tolerance, limits, check)
            surfaces = (_unavailable_metrics(SURFACE_METRICS, missing) if missing else
                tuple(ComparisonMetric(k, METHOD_VERSION, values[k], '1' if k == 'surface_dice' else 'mm')
                      for k in SURFACE_METRICS))
            rows.append(ComparisonPairResult(pair, status, metrics + surfaces, tolerance))
        if progress:
            progress((index + 1) / len(selection.pairs))
    _check(check)
    return ComparisonResult('run:' + uuid4().hex, case.case_id, case.current.sha256,
        re, co, tuple(rows), Attribution.capture(user), started, utc_now_iso(), __version__,
        schema_version='comparison:2', geometry=geometry, surface_tolerance_mm=surface_tolerance_mm)
