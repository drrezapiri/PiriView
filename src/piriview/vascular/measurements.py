"""Vascular context on shared records; no second measurement or history store."""
from functools import lru_cache
from dataclasses import asdict
from hashlib import sha256
import json
from piriview.measurements.models import MeasurementAssociation
from .cpr import arc_length_mm


def geometry_fingerprint(path):
    return fingerprint(path.source, path.points, path.smooth, path.smoothing_method, path.smoothing_iterations, path.smooth_support)


@lru_cache(maxsize=64)
def fingerprint(source, points, smooth, method, iterations, support=None):
    # Names/visibility/provenance are deliberately not geometry revisions.
    geometry = (asdict(source), points, smooth, method if smooth else None,
                iterations if smooth and method == 'chaikin-v1' else None)
    # Keep every pre-refinement project's measurement fingerprint unchanged.
    if support is not None:geometry = (*geometry, asdict(support))
    return sha256(json.dumps(geometry,
                             separators=(',', ':')).encode()).hexdigest()


@lru_cache(maxsize=64)
def path_length(path):
    return arc_length_mm(path)


def association(path, position):
    return MeasurementAssociation('vascular', path.case_id, path.path_id, geometry_fingerprint(path), position)


def belongs(item, path):
    context = item.association
    return bool(path is not None and context and context.namespace == 'vascular' and context.case_id == path.case_id
                and context.owner_id == path.path_id and item.source_id == path.source.image_id)


def needs_review(item, path):
    return not belongs(item, path) or item.association.geometry_fingerprint != geometry_fingerprint(path)


class MeasurementHistoryBridge:
    """Join existing VASC operations to the shared MeasurementService history."""
    def __init__(self, vascular, measurements):
        self.vascular, self.measurements = vascular, measurements
        measurements.register_history_peer(lambda: vascular.annotations, self.restore, self.reconcile)
        vascular.history = self
        # Compatibility for VASC's existing UI/diagnostic history length readout.
        vascular._undo, vascular._redo = measurements._undo, measurements._redo

    def restore(self, annotations):
        selected, point = self.vascular.selected_id, self.vascular.selected_point
        self.vascular.cancel()
        self.vascular.editing = None
        self.vascular.annotations = annotations
        path=self.vascular.get(selected) if selected else None
        self.vascular.selected_id=selected if path else None
        self.vascular.selected_point=point if path and point is not None and point<len(path.points) else None
        if self.vascular.orthogonal() is None:self.vascular.selected_orthogonal_id = None
        self.vascular.revision += 1

    def execute(self, action):
        return self.measurements.transaction(action)

    def reconcile(self):
        from dataclasses import replace
        paths = {p.path_id:p for p in self.vascular.annotations.paths}
        records = tuple(a for a in self.measurements.records() if a.association is None or
            a.association.namespace != 'vascular' or a.association.case_id != self.vascular.annotations.case_id or
            a.association.owner_id in paths)
        if records != self.measurements.records():
            selected=self.measurements.selected_id
            self.measurements._commit(records,selected if any(a.annotation_id==selected for a in records) else None)
        ids = {a.annotation_id for a in records}
        views = tuple(replace(v, recalled_measurement_id=None) if v.recalled_measurement_id and
                      v.recalled_measurement_id not in ids else v for v in self.vascular.annotations.views)
        if views != self.vascular.annotations.views:self.vascular._commit(self.vascular.annotations.paths, views)

    def dirty(self):
        def vascular_records(records):
            return tuple(a for a in records if a.association and a.association.namespace == 'vascular'
                         and a.association.case_id == self.vascular.annotations.case_id)
        return vascular_records(self.measurements.records()) != vascular_records(self.measurements.saved_records)


def sanitize_associations(vascular, measurements):
    """Malformed optional links must not discard valid physical annotations."""
    from dataclasses import replace
    paths={p.path_id:p for p in vascular.annotations.paths}
    records=[]
    for item in measurements.records():
        context=item.association
        if context and context.namespace=='vascular':
            path=paths.get(context.owner_id)
            if path is None or not belongs(item,path):item=replace(item,association=None)
        records.append(item)
    measurements.restore(records)
    by_id={a.annotation_id:a for a in records}
    views=[]
    for view in vascular.annotations.views:
        if view.recalled_measurement_id:
            item=by_id.get(view.recalled_measurement_id);path=paths.get(view.path_id)
            if item is None or path is None or not belongs(item,path):view=replace(view,recalled_measurement_id=None)
        views.append(view)
    vascular.restore(replace(vascular.annotations,views=tuple(views)))
