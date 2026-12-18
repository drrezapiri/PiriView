"""Typed application preferences; no widgets, image data or session state."""

from dataclasses import dataclass, fields
import re
from piriview.core.roi import RoiAssistance
from piriview.quantification.registry import DEFAULT_METRICS, validate_metric_selection


@dataclass(frozen=True)
class OverlayColors:
    crosshair: str = "#ffdf63"
    axial: str = "#ff6363"
    coronal: str = "#60df91"
    sagittal: str = "#6caeff"

    def __post_init__(self):
        for field in fields(self):
            color = getattr(self, field.name)
            if not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
                raise ValueError(f"{field.name} color must be an RGB hex value (#RRGGBB)")
            object.__setattr__(self, field.name, color.lower())

    def locator_color(self, orientation: str) -> str:
        return {"axial": self.axial, "coronal": self.coronal}.get(orientation, self.sagittal)


@dataclass(frozen=True)
class MeasurementAppearance:
    color: str = "#ffe382"
    selected_color: str = "#65e8ff"
    text_color: str = "#ffe382"
    show_name: bool = False
    show_note: bool = True
    show_distance: bool = True
    show_area: bool = True
    show_mean: bool = True
    show_sd: bool = True
    show_min: bool = False
    show_max: bool = False
    show_count: bool = False
    show_radius: bool = False
    show_diameter: bool = False
    fill_opacity: float = .08
    show_roi_dimensions: bool = True
    show_roi_axes: bool = True

    def __post_init__(self):
        for key in ("color", "selected_color", "text_color"):
            value = getattr(self, key)
            if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
                raise ValueError("Measurement colors require RGB hex values")
            object.__setattr__(self, key, value.lower())
        for key in (field.name for field in fields(self) if field.name.startswith("show_")):
            if type(getattr(self, key)) is not bool:
                raise ValueError("Measurement label options must be boolean")
        if type(self.fill_opacity) not in (int, float) or not 0 <= self.fill_opacity <= .5:
            raise ValueError("ROI fill opacity must be between 0 and 0.5")


@dataclass(frozen=True)
class ApplicationPreferences:
    overlay_colors: OverlayColors = OverlayColors()
    theme: str = "system"
    measurements: MeasurementAppearance = MeasurementAppearance()
    roi_assistance: RoiAssistance = RoiAssistance()
    cursor_value_overlay: bool = False
    segment_brush_diameter_mm: float = 10.0
    statistics_export_format: str = "xlsx"
    statistics_metrics: tuple[str, ...] = DEFAULT_METRICS

    statistics_sections: tuple[tuple[str, bool], ...] = ()
    statistics_setup_metrics: tuple[tuple[str, tuple[str, ...]], ...] = ()
    statistics_decimals: int = 2

    rendering_performance: str = "automatic"
    seed_threshold_mode: str = "manual"
    seed_growth_mode: str = "free"
    seed_preview: bool = True

    def __post_init__(self):
        if self.seed_threshold_mode not in ("manual", "adaptive") or self.seed_growth_mode not in ("free", "compact"):
            raise ValueError("Invalid Seeded 3D modes")
        if type(self.seed_preview) is not bool:
            raise ValueError("Seed preview preference must be boolean")
        from .performance import PERFORMANCE_PROFILES
        if self.rendering_performance not in PERFORMANCE_PROFILES:
            raise ValueError("Invalid rendering Performance/Quality profile")
        if type(self.statistics_decimals) is not int or not 0 <= self.statistics_decimals <= 10:
            raise ValueError("Statistics decimal places must be between 0 and 10")
        if (type(self.statistics_sections) is not tuple or len(self.statistics_sections) > 4
                or len(dict(self.statistics_sections)) != len(self.statistics_sections)
                or any(k not in ('source', 'region', 'metrics', 'more') or type(v) is not bool
                       for k, v in self.statistics_sections)):
            raise ValueError("Invalid statistics section preferences")
        profiles = {f'{p}:{s}' for p in ('ct', 'pet_suv', 'pet_activity', 'pet_image', 'generic')
                    for s in ('volume', 'oblique_plane', 'measurement_plane', 'measurement_slab')}
        if (type(self.statistics_setup_metrics) is not tuple or len(self.statistics_setup_metrics) > len(profiles)
                or len(dict(self.statistics_setup_metrics)) != len(self.statistics_setup_metrics)):
            raise ValueError("Invalid statistics metric profiles")
        for profile, metrics in self.statistics_setup_metrics:
            if profile not in profiles or type(metrics) is not tuple:
                raise ValueError("Invalid statistics metric profile")
            if metrics:
                validate_metric_selection(metrics)
        validate_metric_selection(self.statistics_metrics)
        if self.statistics_export_format not in ("xlsx", "csv_zip"):
            raise ValueError("Statistics export format must be xlsx or csv_zip")
        if not isinstance(self.overlay_colors, OverlayColors):
            raise TypeError("Preferences require typed overlay colors")
        if self.theme not in ("system", "light", "dark"):
            raise ValueError("Theme must be system, light or dark")
        if not isinstance(self.measurements, MeasurementAppearance):
            raise TypeError("Preferences require typed measurement appearance")
        if not isinstance(self.roi_assistance, RoiAssistance):
            raise TypeError("Preferences require typed ROI assistance defaults")
        if type(self.cursor_value_overlay) is not bool:
            raise ValueError("Cursor value visibility must be boolean")
        if type(self.segment_brush_diameter_mm) not in (int, float) or not .1 <= self.segment_brush_diameter_mm <= 500:
            raise ValueError("Brush diameter must be between 0.1 and 500 mm")
