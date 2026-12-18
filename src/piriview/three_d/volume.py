"""Backend-independent CT volume presets and interaction quality settings."""
from dataclasses import dataclass


@dataclass(frozen=True)
class CTVolumePreset:
    key: str
    name: str
    colors: tuple[tuple[float, tuple[float, float, float]], ...]
    opacities: tuple[tuple[float, float], ...]


# These transfer functions are display presets. They never classify tissue or
# alter source values. Opacities are multiplied by the scene's volume opacity.
CT_VOLUME_PRESETS = (
    CTVolumePreset(
        "lung", "Lung",
        ((-1000., (0.02, 0.03, 0.05)), (-700., (0.20, 0.24, 0.30)),
         (-350., (0.55, 0.48, 0.42)), (50., (0.86, 0.72, 0.62)),
         (500., (1.00, 0.96, 0.90))),
        ((-1024., 0.), (-900., 0.), (-750., .025), (-500., .08),
         (-200., .18), (300., .32), (1200., .60))),
    CTVolumePreset(
        "soft_tissue", "Soft tissue",
        ((-200., (0.12, 0.02, 0.02)), (-80., (0.42, 0.12, 0.10)),
         (40., (0.82, 0.55, 0.45)), (150., (0.94, 0.75, 0.63)),
         (500., (1.00, 0.95, 0.88))),
        ((-200., 0.), (-100., .02), (20., .06), (80., .18),
         (300., .50), (1000., .70))),
    CTVolumePreset(
        "bone", "Bone",
        ((100., (0.20, 0.12, 0.08)), (300., (0.72, 0.54, 0.36)),
         (700., (0.95, 0.88, 0.72)), (1500., (1.00, 1.00, 0.98))),
        ((-1024., 0.), (100., 0.), (250., .05), (500., .30),
         (1000., .75), (2500., 1.00))),
)

CT_VOLUME_PRESET_BY_KEY = {item.key: item for item in CT_VOLUME_PRESETS}

# Sample distance is expressed in the native VTK image index coordinates.
# Interaction quality favors responsiveness; High matches the proven 3D-0
# diagnostic distance. It affects display sampling only.
CT_VOLUME_SAMPLE_DISTANCE = {
    "interactive": 1.50,
    "balanced": 0.75,
    "high": 0.35,
}
