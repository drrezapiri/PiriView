"""Versioned, atomic user-preference storage; separate from project serialization."""

from dataclasses import asdict
import json
import os
from pathlib import Path
import tempfile

from .models import ApplicationPreferences, OverlayColors, MeasurementAppearance
from piriview.core.roi import RoiAssistance


class UnsupportedPreferencesVersion(ValueError):
    pass


class JsonPreferencesStore:
    def __init__(self, path: Path):
        self.path = Path(path)

    def load(self) -> ApplicationPreferences:
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return ApplicationPreferences()
        payload = json.loads(text)
        if not isinstance(payload, dict):
            raise ValueError("Preferences must be a JSON object")
        version = payload.get("schema_version")
        if type(version) is not int:
            raise ValueError("Preferences schema version is missing or invalid")
        if version not in (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13):
            raise UnsupportedPreferencesVersion(f"Unsupported preferences schema version: {version}")
        colors = payload.get("overlay_colors", {})
        if not isinstance(colors, dict):
            raise ValueError("Overlay colors must be a JSON object")
        # Version 1 had only overlay colors. Preserve them and follow the system.
        appearance = payload.get("measurements", {}) if version >= 3 else {}
        if not isinstance(appearance, dict):
            raise ValueError("Measurement appearance must be a JSON object")
        assistance = payload.get("roi_assistance", {}) if version >= 5 else {}
        if not isinstance(assistance, dict):
            raise ValueError("ROI assistance must be a JSON object")
        return ApplicationPreferences(OverlayColors(**colors), payload.get("theme", "system") if version >= 2 else "system",
                                      MeasurementAppearance(**appearance), RoiAssistance(**assistance),
                                      payload.get("cursor_value_overlay", False) if version >= 6 else False,
                                      payload.get("segment_brush_diameter_mm", 10.) if version >= 7 else 10.,
                                      payload.get("statistics_export_format", "xlsx") if version >= 8 else "xlsx",
                                      tuple(payload.get("statistics_metrics", ApplicationPreferences().statistics_metrics)) if version >= 9 else ApplicationPreferences().statistics_metrics,
                                      tuple((k, v) for k, v in payload.get('statistics_sections', ())) if version >= 10 else (),
                                      tuple((k, tuple(v)) for k, v in payload.get('statistics_setup_metrics', ())) if version >= 10 else (),
                                      payload.get('statistics_decimals', 2) if version >= 11 else 2,
                                      payload.get('rendering_performance', 'automatic') if version >= 12 else 'automatic',
                                      payload.get('seed_threshold_mode', 'manual') if version >= 13 else 'manual',
                                      payload.get('seed_growth_mode', 'free') if version >= 13 else 'free',
                                      payload.get('seed_preview', True) if version >= 13 else True)

    def save(self, preferences: ApplicationPreferences) -> None:
        payload = {"schema_version": 13, **asdict(preferences)}
        text = json.dumps(payload, indent=2) + "\n"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent,
                                             prefix=self.path.name + ".", suffix=".tmp", delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(text)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
