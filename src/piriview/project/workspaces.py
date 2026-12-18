"""Bounded project workspace metadata; active navigation keeps its existing slot.

Only inactive view snapshots live here. Nav2 remains their runtime owner, and
images, segmentations and vascular annotations retain their existing stores.
"""
from copy import deepcopy
from dataclasses import dataclass, field, replace

from piriview.core.workspace import CollageLayout, WorkspacePresentation
from piriview.navigation.service import NavigationService


WORKSPACE_DOMAINS = {"standard": "viewer", "vascular": "viewer", "lung": "lung"}
VIEW_FIELDS = ("layout", "maximized_cell_id", "restore_layout", "dividers", "tool", "locator_planes")


def view_presentation(presentation):
    """Keep essential view controls, not window/palette preferences or widget state."""
    return WorkspacePresentation(**{key: deepcopy(getattr(presentation, key)) for key in VIEW_FIELDS})


@dataclass(frozen=True)
class WorkspaceView:
    navigation: dict
    presentation: WorkspacePresentation


@dataclass(frozen=True)
class WorkspaceState:
    active_workspace: str = "standard"
    inactive: dict[str, WorkspaceView] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()  # Load diagnostics, never serialized.

    def __post_init__(self):
        if self.active_workspace not in WORKSPACE_DOMAINS:
            raise ValueError("Unknown project workspace")
        allowed = {"viewer", "lung"} - {WORKSPACE_DOMAINS[self.active_workspace]}
        if not isinstance(self.inactive, dict) or not set(self.inactive) <= allowed:
            raise ValueError("Invalid inactive workspace domains")
        if any(not isinstance(view, WorkspaceView) for view in self.inactive.values()):
            raise ValueError("Invalid inactive workspace view")


def encode_workspace_state(state):
    if state is None:
        return None
    return dict(active_workspace=state.active_workspace, inactive={
        key: dict(navigation=deepcopy(view.navigation), presentation={
            name: deepcopy(getattr(view.presentation, name)) for name in VIEW_FIELDS})
        for key, view in state.inactive.items()})


def decode_workspace_state(payload):
    """Optional metadata may fall back; required project/source validation does not."""
    if payload is None:
        return None
    if (not isinstance(payload, dict) or set(payload) != {"active_workspace", "inactive"}
            or not isinstance(payload.get("active_workspace"), str)
            or payload["active_workspace"] not in WORKSPACE_DOMAINS
            or not isinstance(payload.get("inactive"), dict)):
        return WorkspaceState(warnings=("Invalid workspace metadata ignored; Standard Viewer restored.",))
    active = payload["active_workspace"]
    inactive, warnings = {}, []
    allowed = {"viewer", "lung"} - {WORKSPACE_DOMAINS[active]}
    for key, value in payload["inactive"].items():
        try:
            if key not in allowed or not isinstance(value, dict) or set(value) != {"navigation", "presentation"}:
                raise ValueError("Unknown or duplicate navigation domain")
            display = value["presentation"]
            if not isinstance(display, dict) or not set(display) <= set(VIEW_FIELDS):
                raise ValueError("Unsupported workspace presentation")
            nav = NavigationService.from_workspace(value["navigation"])
            inactive[key] = WorkspaceView(nav.workspace_snapshot(), WorkspacePresentation.from_dict(display))
        except (ValueError, TypeError, KeyError):
            warnings.append("Invalid inactive workspace view ignored.")
    return WorkspaceState(active, inactive, tuple(warnings))


def _validate_lung_triplet(imaging, navigation):
    ids = tuple((navigation.context(i) or {}).get("dataset_id") for i in range(3))
    if ids == (None, None, None) and all(navigation.context(i) is None for i in range(3, navigation.cell_count)):
        return
    fusion = imaging.fusion_descriptor(ids[0])
    if fusion is None or ids[1:] != (fusion.base_dataset_id, fusion.overlay_dataset_id):
        raise ValueError("Saved Lung Fusion/Background/Overlay identities do not match")


def prepare_workspace_views(imaging, segmentation, navigation, presentation, state, validate, *, strict=False):
    """Validate each domain off the live owners, then construct one Nav2 service."""
    if state is None:
        return navigation, presentation, WorkspaceState()
    active = WORKSPACE_DOMAINS[state.active_workspace]
    warnings = list(state.warnings)
    if active == "lung":
        try:
            _validate_lung_triplet(imaging, navigation)
        except ValueError:
            if strict:
                raise
            navigation = NavigationService(navigation.cell_count)
            navigation.select_cell(0)
            presentation = replace(presentation, layout=CollageLayout.GRID.value,
                maximized_cell_id=None, restore_layout=None, dividers={}, tool="none",
                locator_planes=False, selected_series_id=None)
            warnings.append("Invalid Lung triplet cleared; no substitute Fusion was loaded.")
    snapshots = {active: navigation.workspace_snapshot()}
    inactive = {}
    for key, view in state.inactive.items():
        try:
            staged = NavigationService.from_workspace(view.navigation, navigation.cell_count)
            validate(imaging, segmentation, staged, view.presentation)
            if key == "lung":
                _validate_lung_triplet(imaging, staged)
            snapshots[key] = staged.workspace_snapshot()
            inactive[key] = WorkspaceView(snapshots[key], view_presentation(view.presentation))
        except (ValueError, TypeError, KeyError):
            if strict:
                raise
            warnings.append(f"Invalid inactive {key} view ignored; its images were not reassigned.")
    staged = NavigationService.from_presentations(snapshots, active, navigation.cell_count)
    return staged, presentation, WorkspaceState(state.active_workspace, inactive, tuple(warnings))
