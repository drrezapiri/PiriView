"""Derived 2D ROI statistics from original scalar planes, never display RGB."""
from collections import OrderedDict
from dataclasses import dataclass, replace
import numpy as np
from piriview.core.slab import SlabSettings
from piriview.imaging.models import LoadedImageDataset
from piriview.imaging.pet import scalar_value_units
from .roi import rasterize
from .recall import geometry_for_view


@dataclass(frozen=True)
class RoiStatistics:
    area_mm2: float
    count: int
    finite_count: int = 0
    mean: float | None = None
    standard_deviation: float | None = None
    minimum: float | None = None
    maximum: float | None = None
    units: str = ""
    layers: tuple = ()
    unavailable: str = ""
    median: float | None = None
    percentiles: tuple = ()

def scalar_statistics(area, count, values, units):
    values = np.asarray(values, dtype=np.float64)
    finite = values[np.isfinite(values)]
    if not len(finite):
        return RoiStatistics(area, count, units=units)
    quantiles = np.percentile(finite, (5, 25, 50, 75, 95), method="linear")
    return RoiStatistics(area, count, len(finite), float(finite.mean()), float(finite.std()),
                         float(finite.min()), float(finite.max()), units,
                         median=float(quantiles[2]),
                         percentiles=tuple((p, float(v)) for p, v in zip((5, 25, 75, 95), quantiles[[0, 1, 3, 4]])))


class StatisticsService:
    def __init__(self, imaging):
        self.imaging = imaging
        self._cache = OrderedDict()
        self._revision = None

    def get(self, item):
        if getattr(item,'surface',None) is not None:
            raise ValueError('CPR surface geometry is not an anatomical statistics plane')
        revision = self.imaging.catalog_revision, self.imaging.alignment_revision
        if self._revision != revision:
            self._cache.clear()
            self._revision = revision
        view = item.view
        if view is None or view.display is None:
            raise ValueError("ROI statistics require saved display conditions")
        settings = SlabSettings(view.display.slab_mode, view.display.slab_thickness_mm)
        key = (item.source_id, item.kind, item.plane, item.points, item.extra_contours, view.orientation, view.slice_index,
               view.oblique, view.plane, settings, view.fusion.dataset_id if view.fusion else None)
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]
        dataset = self.imaging.load_reference(item.source_id)
        sampling_plane = geometry_for_view(dataset, view)
        region, mask = rasterize(item, sampling_plane)
        count = int(mask.sum())
        area = count * float(np.linalg.norm(np.cross(sampling_plane.row_step, sampling_plane.column_step)))
        if view.orientation == 'plane':
            from .roi import analytic_area
            area = analytic_area(item)  # Physical contour metric; independent of derived grid resolution.
        result = RoiStatistics(area, count)
        if isinstance(dataset, LoadedImageDataset):
            if view.orientation == 'plane':
                from .recall import sample_saved_plane
                pixels = sample_saved_plane(dataset, sampling_plane)
            else: pixels = self.imaging.slab_plane(item.source_id, view.orientation, view.slice_index, settings, view.oblique).plane.pixels
            if pixels.shape != sampling_plane.shape:
                raise ValueError("ROI statistics plane does not match its saved grid")
            values = pixels[region][mask].astype(np.float64)
            units = scalar_value_units(dataset)
            result = scalar_statistics(area, count, values, units)
            if view.fusion:
                fusion = self.imaging.fusion_descriptor(view.fusion.dataset_id)
                if fusion is None or (fusion.base_dataset_id, fusion.overlay_dataset_id) != (item.source_id, view.fusion.overlay_source_id):
                    raise ValueError("Original fusion recipe is unavailable")
                overlay = self.imaging.load_reference(fusion.overlay_dataset_id)
                values = self.imaging.fusion_overlay(fusion.dataset_id, view.orientation, view.slice_index, settings, view.oblique)
                overlay_units = scalar_value_units(overlay)
                pet = (scalar_statistics(area, count, values[region][mask], overlay_units) if values is not None else
                       RoiStatistics(area, count, units=overlay_units, unavailable="Alignment unavailable"))
                result = replace(result, layers=(("CT", result), ("Overlay", pet)))
        self._cache[key] = result
        while len(self._cache) > 128:
            self._cache.popitem(last=False)
        return result


def projection_caption(view):
    display = view.display if view else None
    return f"{display.slab_mode} {display.slab_thickness_mm:g} mm · 2D" if display and display.slab_mode != "Off" else ""
