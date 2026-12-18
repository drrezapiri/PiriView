"""Prepare new owner records off-thread; publication remains a controller action."""
from dataclasses import dataclass
import json
from uuid import NAMESPACE_URL, uuid5

import numpy as np

from piriview.segmentation.editing import EditingMixin
from piriview.core.prediction_provenance import PredictionProvenance
from piriview.segmentation.models import LabelMap, SegmentLabel

COLOURS = ((255, 90, 60), (60, 210, 255), (255, 210, 60), (180, 100, 255), (70, 240, 130))


@dataclass(frozen=True)
class PreparedPredictionAdoption:
    pending: tuple
    maps: tuple[LabelMap, ...]
    segmentation_revision: int
    accepting_user_id: str


def prepare_adoption(pending, accepted_by, segmentation_revision):
    if not pending or len({p.output_id for p in pending}) != len(pending):
        raise ValueError('Prediction outputs are missing or duplicated')
    maps = []
    compact = sum(item.labels.values.nbytes for item in pending) > EditingMixin.HISTORY_BYTES
    for p in pending:
        evidence = json.loads(p.evidence_json)
        component = evidence['model']['component']
        snapshot = p.source.snapshot
        provenance = PredictionProvenance(
            p.job_id, p.output_id, snapshot.owner_id, tuple(snapshot.values.shape), tuple(float(v) for v in snapshot.affine),
            p.source_content_sha256, p.source_geometry_sha256, p.labels.slice_index,
            p.initiated_by, accepted_by, p.run_evidence_json or p.evidence_json)
        labels = tuple(SegmentLabel(v['value'], v['name'], COLOURS[i % len(COLOURS)], created_by=accepted_by, origin='ai_prediction')
                       for i, v in enumerate(v for v in component['outputs'][0]['labels'] if v['value'] != 0))
        identity = 'seg:' + str(uuid5(NAMESPACE_URL, 'piriview:prediction:' + p.job_id + ':' + p.output_id))
        name = component['component_id'] + (f' — slice {p.labels.slice_index + 1}' if p.labels.slice_index is not None else '')
        values = p.labels.values
        if compact and max(v['value'] for v in component['outputs'][0]['labels']) <= 255:
            values = values.astype(np.uint8, copy=False)
        maps.append(LabelMap(identity, '', name, values, p.labels.affine, snapshot.owner_id,
                             labels, 'Reviewed AI prediction; ' + p.labels.coverage, created_by=accepted_by,
                             prediction_provenance=provenance))
    return PreparedPredictionAdoption(tuple(pending), tuple(maps), segmentation_revision, accepted_by.user_id)
