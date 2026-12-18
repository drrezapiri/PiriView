"""Assisted draft operations on the existing measurement owner."""
from dataclasses import dataclass, replace
import numpy as np
from .assistance import prepare, magnetic_path, smart_selection, region_contours
from .models import RoiAnalysis, SmartAddition, RulerDraft, MAX_ROI_POINTS
from .roi import rasterize


@dataclass(frozen=True)
class GuidanceRequest:
    draft: object
    pixels: object
    guide: object
    options: object
    window: tuple | None
    point: tuple
    action: str


@dataclass(frozen=True)
class GuidanceResult:
    guide: object
    points: tuple
    lower: float | None = None
    upper: float | None = None
    extra_contours: tuple = ()
    notice: str = ""
    unchanged: bool = False


def compute_guidance(request):
    """Worker entry point: immutable snapshots in, plain Python result out."""
    draft = request.draft
    guide = request.guide or prepare(request.pixels, draft.target.plane, request.options, request.window,
                                     magnetic=draft.kind == "magnetic")
    coords = lambda p: draft.target.plane.geometry.pixel_coordinates(p)[:2]
    if draft.kind == "smart":
        previous = None
        if draft.addition_base is not None:
            region, previous = rasterize(draft.addition_base, draft.target.plane)
            footprint = np.zeros(guide.pixels.shape, bool)
            footprint[region] = previous
            previous = footprint
        mask, low, high, notice = smart_selection(guide, coords(request.point), request.options, previous)
        if previous is not None and np.array_equal(mask, previous):
            return GuidanceResult(guide, (), low, high, notice=notice or "This seed adds no new pixels. Existing contour kept.", unchanged=True)
        contours = region_contours(mask) if mask.any() else ()
        return GuidanceResult(guide, contours[0] if contours else (), low, high, contours[1:], notice)
    end = draft.points[0] if request.action == "close" else request.point
    points = magnetic_path(guide, coords(draft.points[-1]), coords(end), request.options.search_margin_mm)
    return GuidanceResult(guide, points)


class AssistedDrawing:
    """Methods of MeasurementService, not another draft or annotation owner."""
    def assistance_request(self, target, point, pixels, options, kind, action, window=None):
        draft = self.draft
        if kind == "smart" and action in ("add", "retune_addition"):
            if action == "retune_addition":
                if draft is None or draft.addition_base is None:
                    raise ValueError("No additional Smart seed to adjust")
            else:
                base = self.candidate() if draft is not None else self.get(self.selected_id)
                if base is None or base.kind != "smart" or base.source_id != target.source_id:
                    raise ValueError("Select and recall the Smart ROI to extend")
                if len(base.analysis.additions) >= 256:
                    raise ValueError("Smart ROI supports at most 256 added seeds")
                view = base.view
                if (not base.plane.coplanar(target.plane) or view is None or target.view is None or
                        (view.orientation, view.slice_index, view.oblique, view.display.slab_mode, view.display.slab_thickness_mm) !=
                        (target.view.orientation, target.view.slice_index, target.view.oblique, target.view.display.slab_mode, target.view.display.slab_thickness_mm)):
                    raise ValueError("Recall the Smart ROI before adding on its original sampling plane and slab")
                original = draft.original if draft else base
                draft = RulerDraft(target, base.annotation_id, base.name, base.points, "addition", original,
                                   label_position=base.label_position, kind="smart", analysis=base.analysis,
                                   extra_contours=base.extra_contours, addition_base=base, addition_seed=point)
            draft = replace(draft, addition_seed=point)
        elif (draft is None or draft.original is not None or draft.kind != kind or
                draft.target != target or kind == "smart" and action == "seed"):
            self.begin(target, point, kind=kind)
            draft = replace(self.draft, points=(point,), endpoint="path" if kind == "magnetic" else "region")
        if draft.ready and kind == "magnetic":
            raise ValueError("Apply or cancel this closed Magnetic preview")
        if action == "close" and len(draft.paths) < 2:
            raise ValueError("Place at least three Magnetic anchors before closing")
        if draft.analysis is not None and kind == "magnetic":
            options, window = draft.analysis.options, draft.analysis.window
        self._draft = replace(draft, invalid_reason="Computing ROI guidance…", ready=False, guidance_notice="")
        guide = getattr(self, "_assisted_guide", None)
        key = (draft.annotation_id, options, window)
        guide = guide[1] if guide is not None and guide[0] == key else None
        return GuidanceRequest(self._draft, pixels, guide, options, window, point, action)

    def accept_assistance(self, request, result=None, error=""):
        if self.draft is not request.draft:
            return False
        draft = self.draft
        if error:
            self._draft = replace(draft, invalid_reason=error)
            return True
        key = (draft.annotation_id, request.options, request.window)
        self._assisted_guide = (key, result.guide)
        if result.unchanged:
            base = draft.addition_base
            self._draft = replace(draft, points=base.points, extra_contours=base.extra_contours,
                                  analysis=base.analysis, ready=True, invalid_reason="", guidance_notice=result.notice,
                                  guidance_range=(result.lower, result.upper))
            return True
        if draft.kind == "smart" and not result.points:
            self._draft = replace(draft, points=(request.point,), analysis=None, ready=False, invalid_reason="",
                                  guidance_notice=result.notice, guidance_range=(result.lower, result.upper))
            return True
        physical = tuple(draft.target.plane.geometry.patient_point(*p) for p in result.points)
        extra = tuple(tuple(draft.target.plane.geometry.patient_point(*p) for p in c) for c in result.extra_contours)
        if draft.kind == "smart":
            if draft.addition_base is not None:
                initial = draft.addition_base.analysis
                addition = SmartAddition(request.point, request.options, result.lower, result.upper, draft.target.view)
                analysis = replace(initial, additions=(*initial.additions, addition))
            else:
                analysis = RoiAnalysis("smart-v1", request.options, draft.target.view, (request.point,),
                                       lower=result.lower, upper=result.upper)
            points, paths, ready = physical, (), True
        else:
            controls = draft.analysis.control_points if draft.analysis else (draft.points[0],)
            if request.action == "hover":
                self._draft = replace(draft, preview_path=physical, invalid_reason="")
                return True
            close = request.action == "close"
            if close:
                points = (*draft.points, *physical[1:-1])
                paths = draft.paths
            elif len(physical) > 1:
                points = (*draft.points, *physical[1:])
                paths = (*draft.paths, physical)
                controls = (*controls, physical[-1])
            else:
                points, paths = draft.points, draft.paths
            ready = close
            analysis = RoiAnalysis("magnetic-v1", request.options, draft.target.view, controls, request.window)
        if len(points) + sum(map(len, extra)) > MAX_ROI_POINTS:
            self._draft = replace(draft, invalid_reason="Contour exceeds 4096 vertices; use a smaller or simpler region")
            return True
        self._draft = replace(draft, points=points, paths=paths, ready=ready, analysis=analysis,
                              preview_path=(), invalid_reason="", extra_contours=extra, guidance_notice=result.notice,
                              guidance_range=(result.lower, result.upper) if draft.kind == "smart" else None)
        return True

    def remove_magnetic_anchor(self):
        draft = self.draft
        if not draft or draft.kind != "magnetic" or draft.original:
            return False
        if draft.paths:
            paths = draft.paths[:-1]
            points = (draft.points[0], *(p for path in paths for p in path[1:]))
            analysis = replace(draft.analysis, control_points=draft.analysis.control_points[:-1])
            self._draft = replace(draft, points=points, paths=paths, analysis=analysis,
                                  preview_path=(), ready=False, invalid_reason="")
        else:
            self.cancel()
        return True
