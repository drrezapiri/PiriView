"""Transient proposal state; accepted paths/history remain VascularService-owned."""

from dataclasses import replace
from uuid import uuid4
import numpy as np
from .models import point, VesselPath
from .tracking import TrackingRequest, TrackingSettings


class TrackingSession:
    def __init__(self, case_id, source, original=None, first=False):
        if original is not None and (
            original.case_id != case_id or original.source != source
        ):
            raise ValueError("Extension requires the original case and source image")
        self.case_id, self.source, self.original, self.first = (
            case_id,
            source,
            original,
            first,
        )
        self.start = original.points[0 if first else -1] if original else None
        self.end = None
        self.guidance = []
        self.settings = TrackingSettings()
        self.revision = 0
        self.proposal = None
        self.proposal_revision = None
        self.segmentation_origin = None

    def set_point(self, kind, physical, index=None):
        physical = point(physical)
        if not self.source.contains(physical):
            raise ValueError("Place the point inside the original source")
        if kind == "start":
            if self.original is not None:
                raise ValueError("An extension starts at the fixed existing endpoint")
            self.start = physical
        elif kind == "end":
            self.end = physical
        elif kind == "guide":
            if index is None:
                if len(self.guidance) >= 62:
                    raise ValueError("At most 62 guidance points are supported")
                self.guidance.append(physical)
            else:
                self.guidance[index] = physical
        else:
            raise ValueError("Unknown tracking point role")
        self.revision += 1

    def delete_guidance(self, index):
        del self.guidance[index]
        self.revision += 1

    def configure(self, settings):
        if settings != self.settings:
            self.settings = settings
            self.revision += 1

    def request(self):
        if self.start is None or self.end is None:
            raise ValueError("Place Start and End first")
        return TrackingRequest(
            self.source, (self.start, *self.guidance, self.end), self.settings
        )

    def receive(self, revision, result):
        if revision != self.revision or result.request != self.request():
            return False
        self.proposal, self.proposal_revision = result, revision
        return True

    @property
    def valid(self):
        return self.proposal is not None and self.proposal_revision == self.revision

    def accept(self, service, user=None):
        if not self.valid:
            raise ValueError("Generate or Retry the current constraints before Accept")
        if (
            service.annotations.case_id != self.case_id
            or service.draft is not None
            or service.editing is not None
        ):
            raise ValueError("The vessel-path context has changed")
        if (
            self.original is not None
            and service.get(self.original.path_id) != self.original
        ):
            raise ValueError("The path changed during tracking; start a new extension")
        item = accepted_path(self, user)
        if self.original is None:
            names = {p.name for p in service.annotations.paths}
            number = 1
            while f"Vessel path {number}" in names:
                number += 1
            item = replace(item, name=f"Vessel path {number}")
        service.put(item)  # Existing shared history joins dependent changes atomically.
        service.select(item.path_id)
        self.proposal_revision = None
        return item


def accepted_path(session, user):
    from piriview.core.provenance import Attribution, LEGACY_ATTRIBUTION

    points = session.proposal.points
    old = session.original
    if old is None:
        return VesselPath(
            uuid4().hex,
            "Vessel path",
            session.case_id,
            session.source,
            points,
            method="segmentation-guided-v1" if session.segmentation_origin else "semi-automatic-ct-v1",
            segmentation_origin=session.segmentation_origin,
            smooth=session.proposal.support is not None,
            smooth_support=session.proposal.support,
            created_by=Attribution.capture(user)
            if user is not None
            else LEGACY_ATTRIBUTION,
        )
    if session.first:
        points = (*reversed(points[1:]), *old.points)
    else:
        points = (*old.points, *points[1:])
    if not old.smooth and session.proposal.support is None:
        return replace(old, points=points, method="semi-automatic-ct-extension-v1")
    # Preserve every represented old chord, including legacy off-curve controls.
    # Existing captured support supplies ordered knots without any spline refit.
    from .point_navigation import control_point_arcs_mm
    from .refinement import capture, curve_arcs
    from .smooth_support import SmoothSupport

    captured = capture(old, old.points, control_point_arcs_mm(old))
    extension = np.asarray(session.proposal.curve or session.proposal.points)
    extension_arcs = curve_arcs(extension)
    extension_knots = (
        np.asarray(session.proposal.support.knots_mm)
        if session.proposal.support is not None
        else curve_arcs(session.proposal.points)
    )
    if session.first:
        extra = extension[::-1]
        reversed_arcs = curve_arcs(extra)
        length = reversed_arcs[-1]
        reversed_indices = (
            len(extension) - 1 - np.searchsorted(extension_arcs, extension_knots)[::-1]
        )
        curve = (*map(tuple, extra[:-1]), *captured.points)
        knots = (
            *reversed_arcs[reversed_indices][:-1],
            *(length + np.asarray(captured.knots_mm)),
        )
        stations = (
            *curve_arcs(extra)[:-1],
            *(length + np.asarray(captured.stations_mm)),
        )
    else:
        length = captured.stations_mm[-1]
        curve = (*captured.points, *map(tuple, extension[1:]))
        knots = (*captured.knots_mm, *(length + extension_knots[1:]))
        stations = (*captured.stations_mm, *(length + curve_arcs(extension)[1:]))
    support = SmoothSupport(points, tuple(knots), curve, tuple(stations))
    return replace(
        old,
        points=points,
        smooth=True,
        smooth_support=support,
        method="semi-automatic-ct-extension-v1",
    )
