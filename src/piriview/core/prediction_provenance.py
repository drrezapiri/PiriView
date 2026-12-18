"""Persisted prediction origin. Pure data: reopening never invokes an AI runtime."""
from dataclasses import asdict, dataclass
import json
import math
import re
from uuid import UUID

import numpy as np

from .provenance import Attribution, attribution_from_dict


MAX_PREDICTION_VOXELS = 1024**3 // 4  # 1 GiB float32 image


@dataclass(frozen=True)
class PredictionProvenance:
    run_id: str
    output_id: str
    source_id: str
    source_shape: tuple[int, int, int]
    source_affine: tuple[float, ...]
    source_content_sha256: str
    source_geometry_sha256: str
    slice_index: int | None
    initiated_by: Attribution
    accepted_by: Attribution
    evidence_json: str
    last_edited_by: Attribution | None = None

    def __post_init__(self):
        if str(UUID(self.run_id)) != self.run_id:
            raise ValueError('Invalid prediction run identity')
        for value in (self.output_id, self.source_id):
            if not isinstance(value, str) or not value.strip() or len(value) > 256:
                raise ValueError('Invalid prediction output/source identity')
        if (len(self.source_shape) != 3 or any(type(n) is not int or not 0 < n <= 16384 for n in self.source_shape)
                or math.prod(self.source_shape) > MAX_PREDICTION_VOXELS):
            raise ValueError('Invalid prediction source extent')
        if (len(self.source_affine) != 16 or not all(type(v) in (float, int) and math.isfinite(v) for v in self.source_affine)):
            raise ValueError('Invalid prediction source affine')
        affine = np.asarray(self.source_affine).reshape(4, 4)
        if not np.allclose(affine[3], (0, 0, 0, 1), rtol=0, atol=1e-10) or abs(np.linalg.det(affine[:3, :3])) < 1e-12:
            raise ValueError('Invalid prediction source affine')
        for value in (self.source_content_sha256, self.source_geometry_sha256):
            if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{64}', value):
                raise ValueError('Invalid prediction source fingerprint')
        if self.slice_index is not None and (type(self.slice_index) is not int or not 0 <= self.slice_index < self.source_shape[0]):
            raise ValueError('Invalid prediction slice coverage')
        if any(not isinstance(a, Attribution) or a.origin != 'local' for a in (self.initiated_by, self.accepted_by)):
            raise ValueError('Prediction requires initiating and accepting user attribution')
        if self.last_edited_by is not None and not isinstance(self.last_edited_by, Attribution):
            raise ValueError('Invalid prediction editor attribution')
        if not isinstance(self.evidence_json, str) or len(self.evidence_json.encode()) > 2 * 1024**2:
            raise ValueError('Prediction evidence exceeds its size limit')
        evidence = json.loads(self.evidence_json)
        json.dumps(evidence, allow_nan=False)
        if not isinstance(evidence, dict) or not evidence or evidence.get('job_id') != self.run_id:
            raise ValueError('Prediction evidence must identify its run')
        object.__setattr__(self, 'source_shape', tuple(self.source_shape))
        object.__setattr__(self, 'source_affine', tuple(self.source_affine))

    @property
    def coverage(self):
        return 'full_volume' if self.slice_index is None else 'single_slice'

    def validate_grid(self, shape, affine, source_id):
        expected = np.asarray(self.source_affine).reshape(4, 4).copy()
        expected_shape = self.source_shape
        if self.slice_index is not None:
            expected[:3, 3] += expected[:3, 2] * self.slice_index
            expected_shape = (1, *expected_shape[1:])
        if source_id != self.source_id or tuple(shape) != expected_shape or not np.allclose(affine, expected, rtol=0, atol=1e-6):
            raise ValueError('Prediction mask does not match its recorded source coverage')

    def to_dict(self):
        data = asdict(self)
        data['evidence'] = json.loads(data.pop('evidence_json'))
        return data

    @classmethod
    def from_dict(cls, payload):
        if not isinstance(payload, dict) or set(payload) != {
            'run_id', 'output_id', 'source_id', 'source_shape', 'source_affine',
            'source_content_sha256', 'source_geometry_sha256', 'slice_index',
            'initiated_by', 'accepted_by', 'last_edited_by', 'evidence'}:
            raise ValueError('Invalid prediction provenance schema')
        values = dict(payload)
        values['evidence_json'] = json.dumps(values.pop('evidence'), sort_keys=True, separators=(',', ':'), allow_nan=False)
        for key in ('initiated_by', 'accepted_by'):
            values[key] = attribution_from_dict(values[key])
        if values['last_edited_by'] is not None:
            values['last_edited_by'] = attribution_from_dict(values['last_edited_by'])
        return cls(**values)
