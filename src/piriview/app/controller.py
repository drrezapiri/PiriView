from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Optional

import numpy as np

from piriview.core.events import ViewerEvent
from piriview.preferences import ApplicationPreferences, PreferencesService
from piriview.app.scroll_sync import ScrollSyncLink, plan_scroll_sync
from piriview.app.series_details import build_series_report
from piriview.app.coordinate_links import CoordinateLinkOption, apply_coordinate_link, coordinate_link_options
from piriview.core.display import PetColormap, PetDisplay
from piriview.core.slab import SlabMode, SlabSettings
from piriview.core.fusion import FusionDisplay
from piriview.fusion.models import FusionSeriesDescriptor
from piriview.imaging.slab import SlabExtent
from piriview.imaging.pet import is_pet_modality, scalar_value_units
from piriview.rendering.pet import default_pet_range
from piriview.imaging.models import DicomDiscoveryResult, DicomSeriesDescriptor
from piriview.imaging.models import LoadedImageDataset
from piriview.imaging.file_models import FileSeriesDescriptor, GridReference, ImageKind
from piriview.imaging.imports import scan_paths
from piriview.app.importing import prepare_import
from piriview.segmentation.service import SegmentationService
from piriview.measurements import MeasurementService
from piriview.app.measurements import MeasurementController
from piriview.segmentation.models import LabelPlane
from piriview.imaging.geometry import PlaneGeometry
from piriview.imaging.relationships import CoordinateBasis
from piriview.imaging.mpr import normalize_orientation
from piriview.imaging.service import ImagingService
from piriview.navigation.service import NavigationService
from piriview.navigation.models import CrosshairSelection, DatasetSliceTarget, SliceTarget
from piriview.three_d.models import SceneState
from piriview.three_d.service import ThreeDService
from piriview.rendering.overlays import LocatorOverlay, ViewportOverlay
from piriview.rendering.window_level import (
    ct_window_preset,
    default_window_level,
)
from piriview.core.provenance import UserIdentity


@dataclass(frozen=True)
class ViewportFrame:
    """Transient read model used to render one exact viewport cell."""

    dataset_id: str
    modality: str
    description: str
    slice_index: int
    slice_count: int
    pixels: np.ndarray
    window_center: Optional[float]
    window_width: Optional[float]
    invert_grayscale: bool
    orientation: str
    orientation_label: str
    pixel_spacing: tuple[float, float]
    geometry: PlaneGeometry | None
    pet_display: PetDisplay | None = None
    pet_units: str = ""
    slab: SlabExtent | None = None
    fusion_display: FusionDisplay | None = None
    overlay_pixels: np.ndarray | None = None
    overlay_invert: bool = False
    image_kind: ImageKind = ImageKind.SCALAR
    color_pixels: np.ndarray | None = None
    label_planes: tuple[LabelPlane, ...] = ()
    excluded_background: bool = False


class ViewerController:
    """Coordinates UI intentions without owning medical/navigation state."""

    def __init__(
        self,
        navigation: NavigationService,
        imaging: Optional[ImagingService] = None,
        preferences: PreferencesService | None = None,
        segmentation: SegmentationService | None = None,
        user: UserIdentity | None = None,
    ):
        self.current_user = user or UserIdentity("local:embedded-session", "Local user")
        self.navigation = navigation
        self.imaging = imaging if imaging is not None else ImagingService()
        self.segmentation = segmentation if segmentation is not None else SegmentationService(self.current_user)
        self.segmentation.set_current_user(self.current_user)
        self.preferences = preferences if preferences is not None else PreferencesService()
        from piriview.project.service import ProjectSession
        self.projects = ProjectSession()
        self._listeners: list[Callable[[ViewerEvent], None]] = []
        self.measurements = MeasurementService(self.current_user)
        from piriview.vascular.service import VascularService
        self.vascular = VascularService()
        from piriview.vascular.measurements import MeasurementHistoryBridge
        MeasurementHistoryBridge(self.vascular, self.measurements)
        self.derived_views = {}  # Transient addressed presentation adapters; no medical datasets.
        self.workspace_leave_guard = None
        # The shell supplies only its typed presentation capture, not data owners.
        self.project_workspace_capture = None
        self.segment_display_provider = None  # Window-local rendering policy, not saved mask visibility.
        self.three_d = ThreeDService()
        self.measurement_tools = MeasurementController(self.navigation, self.imaging, self.measurements, self._emit,
                                                       self.assignment_context, self.derived_views, self.annotations_editable)
        from piriview.app.segmentation import SegmentationController
        self.segment_tools = SegmentationController(self.navigation, self.imaging, self.segmentation, self._emit, self.derived_views,self.annotations_editable)
        from piriview.quantification.adapters import OwnerInputs
        from piriview.quantification.service import StatisticsService
        self.statistics = StatisticsService(OwnerInputs(self.imaging, self.segmentation, self.measurements))
        self._statistics_selection = 0
        from piriview.app.batch import BatchController
        self.batch = BatchController(self)


    def capture_project(self, presentation):
        from piriview.project.service import capture_workspace
        return capture_workspace(self.imaging, self.segmentation, self.navigation, presentation, self.measurements,
                                 self.three_d, self.projects.provenance, self.current_user, self.statistics.archive, self.vascular,
                                 self.project_workspace_capture() if self.project_workspace_capture is not None else None)

    def save_project(self, capture, path):
        self.batch.check_standalone_destination(path)
        self._standalone_path(path)
        from piriview.project.service import save_workspace
        saved = save_workspace(capture, path)
        self.projects.provenance = capture.project_provenance
        self.vascular.mark_saved(capture.vascular_annotations)
        self.measurements.mark_saved(capture.measurements)
        return saved

    def project_stamp(self):
        from piriview.project.service import workspace_stamp
        return (*workspace_stamp(self.imaging, self.segmentation, self.navigation, self.measurements, self.three_d, self.vascular),
                self.statistics.archive_revision)

    @staticmethod
    def _standalone_path(path):
        from pathlib import Path
        for parent in Path(path).expanduser().resolve().parents:
            if parent.name.casefold().endswith((".piribatch.cases", ".piribatchproject", ".piriassignments")):
                raise ValueError("Open managed checkpoints through the authorized Batch or assignment workspace.")

    def read_project(self, path):
        self._standalone_path(path)
        from piriview.project.serializer import ProjectSerializer
        from piriview.project.sources import SourceResolver
        document = ProjectSerializer.load(path)
        resolver = SourceResolver(document.sources, path)
        resolver.resolve()
        return document, resolver

    def prepare_project(self, document, resolver):
        from piriview.project.service import prepare_workspace
        return prepare_workspace(document, resolver)

    def commit_project(self, prepared, path, stamp, *, _batch=False, _notify=True, _reviewed=False):
        if not _batch:
            self.batch.require_inactive()
            if not _reviewed:
                self.require_workspace_leave()
        from piriview.project.service import commit_workspace
        if self.statistics.archive_revision != stamp[-1]:
            raise ValueError('Statistics history changed while loading. Open the project again.')
        commit_workspace(prepared, self.imaging, self.segmentation, self.navigation, stamp[:-1], self.measurements, self.three_d, self.vascular)
        self.derived_views.clear()
        self.statistics.restore_archive(prepared.analyses, prepared.analysis_freshness)
        self.projects.path = str(path)
        self.projects.provenance = prepared.project_provenance
        if _notify:
            self.notify_project_loaded(prepared.presentation, workspace_state=prepared.workspace_state)

    def notify_derived_view_changed(self,cell_id):
        self._emit(ViewerEvent(topic='derived_view_changed',cell_id=cell_id))

    def activate_annotation_tool(self,owner):
        self._emit(ViewerEvent(topic='annotation_tool_activated',payload={'owner':owner}))

    def notify_vascular_changed(self):
        self._emit(ViewerEvent(topic="vascular_changed"))

    def annotations_editable(self):
        return not self.batch.active or self.batch.store.permits('edit', case_id=self.batch.active_case_id)

    def confirm_workspace_leave(self):
        if not self.vascular.dirty:
            return True
        return bool(self.workspace_leave_guard and self.workspace_leave_guard())

    def require_workspace_leave(self):
        if not self.confirm_workspace_leave():
            from piriview.core.events import WorkspaceChangeCancelled
            raise WorkspaceChangeCancelled('Workspace change cancelled; vessel paths were preserved')

    def notify_project_loaded(self, presentation, *, preserve_window=False, workspace_state=None):
        self._emit(ViewerEvent(topic="project_loaded", payload={
            "presentation": presentation, "preserve_window": preserve_window, "workspace_state": workspace_state}))

    def plan_series_removal(self, dataset_id):
        from .series_removal import prepare
        return prepare(self, dataset_id)

    def remove_series(self, plan):
        from .series_removal import commit
        commit(self, plan)

    def three_d_options(self):
        return self.three_d.options(self.imaging, self.segmentation)

    def three_d_state(self):
        return self.three_d.reconciled_state(self.imaging, self.segmentation)

    def configure_three_d(self, state):
        result = self.three_d.set_state(state, self.imaging, self.segmentation)
        self._emit(ViewerEvent(topic="three_d_changed"))
        return result

    def select_three_d_segmentation(self, segmentation_id):
        return self.configure_three_d(self.three_d.default_state(
            self.imaging, self.segmentation, segmentation_id))

    def three_d_plane_count(self, state):
        return self.three_d.plane_count(state, self.imaging, self.segmentation)

    def three_d_scene(self):
        state = self.three_d.reconciled_state(self.imaging, self.segmentation)
        self.three_d.set_state(state, self.imaging, self.segmentation)
        return self.three_d.scene_data(self.imaging, self.segmentation)

    def apply_three_d_child_state(self, payload):
        return self.configure_three_d(SceneState.from_dict(payload))

    def user_preferences(self) -> ApplicationPreferences:
        return self.preferences.current

    def set_user_preferences(self, preferences: ApplicationPreferences) -> None:
        self.preferences.set(preferences)
        self._emit(ViewerEvent(topic="preferences_changed"))

    def subscribe(self, listener: Callable[[ViewerEvent], None]) -> None:
        if listener not in self._listeners:
            self._listeners.append(listener)

    def scan_import(self, paths):
        return scan_paths(paths)

    def prepare_import(self, scan, choices, *, replace_workspace: bool, cancel=None):
        return prepare_import(self.imaging, scan, choices, replace_workspace=replace_workspace, segmentation=self.segmentation, cancel=cancel)

    def commit_import(self, prepared) -> None:
        self.batch.require_inactive()
        if prepared.replace_workspace:
            self.require_workspace_leave()
        if ((prepared.segmentation_revision is not None and prepared.segmentation_revision != self.segmentation.revision)
                or (prepared.alignment_revision is not None and prepared.alignment_revision != self.imaging.alignment_revision)):
            raise ValueError("Workspace changed: segments or alignment changed after preview; review the import again")
        for item in prepared.segmentations:
            self.segmentation.validate_associations(item, item.image_associations)
        self.imaging.commit_import(prepared.descriptors, prepared.datasets,
            replace_workspace=prepared.replace_workspace, expected_revision=prepared.catalog_revision)
        if not prepared.replace_workspace:
            for descriptor in prepared.descriptors:
                if getattr(descriptor, 'ct_modality_reviewed', False):
                    self.navigation.update_source_modality(descriptor.dataset_id, descriptor.modality)
        self.segmentation.commit(prepared.segmentations, replace_workspace=prepared.replace_workspace)
        if prepared.replace_workspace:
            from piriview.quantification.history import AnalysisArchive
            self.statistics.restore_archive(AnalysisArchive())
            self.measurements.restore(())
            self.vascular.restore()
            self.derived_views.clear()
            self.projects.path = None
            self.projects.provenance = None
            self.navigation.reset()
            self.navigation.select_cell(0, reason="workspace replaced")
        self._emit(ViewerEvent(topic="workspace_imported", payload={
            "replaced": prepared.replace_workspace, "notices": prepared.notices}))

    def clear_workspace(self, *, reason='workspace cleared', reviewed=False) -> None:
        """Return all live workspace owners to their startup state."""
        if not reviewed:
            self.require_workspace_leave()
        self.imaging.adopt_workspace(ImagingService())
        self.segmentation.commit((), replace_workspace=True)
        self.measurements.restore(())
        self.vascular.restore()
        self.derived_views.clear()
        self.navigation.reset()
        self.three_d.adopt(ThreeDService())
        self.projects.path = None
        self.projects.provenance = None
        from piriview.quantification.history import AnalysisArchive
        self.statistics.restore_archive(AnalysisArchive())
        self._emit(ViewerEvent(topic='workspace_imported', payload={
            'replaced': True, 'notices': (), 'reason': str(reason)}))

    def accept_ai_predictions(self, runtime, prepared):
        """GUI-owner publication; the runtime serializes it against cancellation."""
        from piriview.ai.execution.adoption import PreparedPredictionAdoption
        if not isinstance(prepared, PreparedPredictionAdoption):
            raise ValueError('Review prediction acceptance first')
        if (self.current_user.user_id != prepared.accepting_user_id
                or runtime.profile_id != self.current_user.user_id):
            raise ValueError('The initiating/accepting session changed')
        def publish():
            for pending in prepared.pending:
                source = pending.source.snapshot
                current = self.imaging.acquire_quantitative_snapshot(source.owner_id, source.revision)
                if current.owner_key != source.owner_key:
                    raise ValueError('The original prediction source changed; run again')
            return self.segmentation.accept_prediction_maps(prepared.maps, prepared.segmentation_revision)
        identities = runtime.accept_predictions(prepared.pending[0].job_id, prepared.pending, publish)
        self._emit(ViewerEvent(topic='segments_changed'))
        return identities

    def segmentation_options(self, cell_id: int):
        target_id = self.segment_tools.source_id(cell_id)
        return self.segmentation.options(target_id, self.imaging.image_coordinate_mapping)

    def segmentation_catalog(self):
        return tuple((item.segmentation_id, item.name) for item in self.segmentation.maps())

    def set_segment_display_provider(self, provider, *, notify=True):
        self.segment_display_provider = provider
        if notify:self._emit(ViewerEvent(topic='segment_preview'))

    def segment_association_session(self, cell_id, segmentation_id):
        from piriview.app.segment_associations import SegmentAssociationSession
        return SegmentAssociationSession(self.navigation, self.imaging, self.segmentation, cell_id, segmentation_id,
                                         context_id=self.segment_tools.source_id)

    def apply_segment_associations(self, session, associations):
        session.commit(associations)
        self._emit(ViewerEvent(topic="segments_changed", cell_id=session.cell_id))

    def set_segment_visible(self, cell_id: int, segmentation_id: str, value: int, visible: bool):
        if not self.navigation.is_cell_visible(cell_id):
            return
        if segmentation_id not in {item[0] for item in self.segmentation_options(cell_id)}:
            return
        self.segmentation.set_label_visible(segmentation_id, value, visible)
        self._emit(ViewerEvent(topic="segments_changed", cell_id=cell_id))

    def set_quantitative_calibration(self, dataset_id, calibration):
        from piriview.imaging.calibration import calibration_matches_modality
        source = self.imaging.loaded_dataset(dataset_id)
        if source and not calibration_matches_modality(source.modality, calibration):
            raise ValueError('Calibration does not match the source modality. Review this original series.')
        self.imaging.set_quantitative_calibration(dataset_id, calibration)
        self._emit(ViewerEvent(topic="datasets_changed", payload={'statistics_calibration_only': True}))

    def unsubscribe(self, listener: Callable[[ViewerEvent], None]) -> None:
        if listener in self._listeners:
            self._listeners.remove(listener)

    def _emit(self, event: ViewerEvent) -> None:
        if hasattr(self, "statistics"):
            if event.topic in ("workspace_imported", "datasets_changed"):
                self.statistics.invalidate(preserve_snapshots=event.topic == 'datasets_changed' and
                    bool((event.payload or {}).get('statistics_calibration_only')))
            elif event.topic == "project_loaded":
                self.detach_statistics_selection()

        if hasattr(self, "segment_tools") and event.topic not in ("segment_preview", "segments_changed", "segment_contours_changed"):
            if self.segment_tools.cancel_if_stale():
                for listener in tuple(self._listeners):
                    listener(ViewerEvent(topic="segment_preview"))
        if event.topic != "measurements_changed":
            draft = self.measurements.draft
            if draft and event.topic == "series_assigned" and event.cell_id == draft.target.cell_id:
                self.measurements.cancel()
            else:
                self.measurement_tools.cancel_if_stale()
        for listener in tuple(self._listeners):
            listener(event)

    def active_cell_id(self) -> Optional[int]:
        return self.navigation.active_cell_id()

    def statistics_choices(self):
        from piriview.app.statistics import choices
        return choices(self.imaging, self.segmentation, self.navigation)

    def statistics_sources(self, segmentation_id, label_value):
        from piriview.app.statistics import sources
        return sources(self.imaging, self.segmentation, segmentation_id, label_value, self.navigation)

    def statistics_binding(self, segmentation_id, label_value, dataset_id):
        from piriview.app.statistics import binding
        return binding(self.imaging, self.segmentation, segmentation_id, label_value, dataset_id)

    def statistics_bindings(self, selected, dataset_id, kind="volume", **options):
        from piriview.app.statistics import analysis_bindings
        return analysis_bindings(self.imaging, self.segmentation, self.navigation,
                                 selected, dataset_id, kind, **options)

    def statistics_measurements(self):
        from piriview.app.statistics import measurement_choices
        return measurement_choices(self.measurements)

    def statistics_measurement_sources(self, annotation_id):
        from piriview.app.statistics import measurement_sources
        return measurement_sources(self.imaging, self.measurements, annotation_id, self.navigation)

    def statistics_measurement_binding(self, annotation_id, dataset_id=None):
        from piriview.app.statistics import measurement_binding
        return measurement_binding(self.imaging, self.measurements, annotation_id, dataset_id)

    def statistics_export_operation(self, result, path, format_, *, overwrite=False, historical=False):
        """Capture export context and return owner-independent file work."""
        freshness = self.statistics.freshness(result.run_id)
        if freshness != "current" and not historical:
            raise ValueError("Confirm historical export for a stale or unverified result")
        user = self.current_user
        if format_ == "csv_zip":
            from piriview.quantification.exporting import export_csv_package
            return lambda: export_csv_package(result, path, user, freshness=freshness, overwrite=overwrite)
        if format_ == "xlsx":
            from piriview.quantification.exporting import export_xlsx
            return lambda: export_xlsx(result, path, user, freshness=freshness, overwrite=overwrite)
        raise ValueError("Unsupported statistics export format")

    def export_statistics(self, result, path, format_, *, overwrite=False, historical=False):
        """Export the supplied immutable result without recalculation or owner access."""
        record = self.statistics_export_operation(result, path, format_, overwrite=overwrite, historical=historical)()
        self.statistics.retain(result, self.current_user, export=record)
        return record

    def detach_statistics_selection(self):
        self._statistics_selection += 1
        self.statistics.detach_selection(self._statistics_selection)
        return self._statistics_selection

    @property
    def statistics_selection_generation(self):
        return self._statistics_selection

    def series_catalog(self) -> tuple[DicomSeriesDescriptor | FusionSeriesDescriptor | FileSeriesDescriptor, ...]:
        return self.imaging.series()

    def series_details_report(self, dataset_id: str) -> str:
        return build_series_report(self.imaging, self.navigation, dataset_id)

    def coordinate_link_options(self, cell_id: int) -> tuple[CoordinateLinkOption, ...]:
        return coordinate_link_options(self.navigation, self.imaging, cell_id)

    def set_series_coordinate_link(self, option: CoordinateLinkOption, enabled: bool) -> None:
        if apply_coordinate_link(self.navigation, self.imaging, option, enabled):
            self._emit(ViewerEvent(topic="coordinate_links_changed", cell_id=option.source_cell_id))

    def open_dicom_folder(
        self,
        folder: str | Path,
        *,
        recursive: bool = True,
    ) -> DicomDiscoveryResult:
        self.batch.require_inactive()
        self.require_workspace_leave()
        result = self.imaging.discover_dicom_folder(folder, recursive=recursive)
        from piriview.quantification.history import AnalysisArchive
        self.statistics.restore_archive(AnalysisArchive())
        self.projects.path = None
        self.projects.provenance = None
        self.segmentation.commit((), replace_workspace=True)
        self.measurements.restore(())
        self.vascular.restore()
        self.derived_views.clear()

        for cell_id in range(self.navigation.cell_count):
            self.navigation.clear_cell(
                cell_id,
                reason="DICOM catalog replaced",
            )
        self.navigation.reset_scroll_sync()
        self.navigation.discard_inactive_presentations()

        self._emit(
            ViewerEvent(
                topic="datasets_changed",
                payload={
                    "root_path": result.root_path,
                    "series_count": result.series_count,
                    "image_count": result.image_count,
                    "scanned_files": result.scanned_files,
                    "ignored_files": result.ignored_files,
                },
            )
        )
        return result

    def select_cell(self, cell_id: int) -> None:
        if not self.navigation.is_cell_visible(cell_id):
            return
        self.navigation.select_cell(cell_id, reason="controller select cell")
        self._emit(ViewerEvent(topic="active_cell_changed", cell_id=int(cell_id)))

    def set_visible_cells(self, cell_ids: tuple[int, ...]) -> None:
        self.navigation.set_visible_cells(cell_ids)
        self._emit(ViewerEvent(topic="visible_cells_changed", cell_id=self.active_cell_id()))

    @staticmethod
    def _loaded_display_window(loaded) -> tuple[float, float]:
        if isinstance(loaded, GridReference):
            return loaded.window_center, loaded.window_width
        if loaded.masked_metadata and loaded.masked_metadata.get('display_defaults'):
            defaults=loaded.masked_metadata['display_defaults']
            return defaults['window_center'],defaults['window_width']
        return default_window_level(
            loaded.volume,
            preferred_center=loaded.window_center,
            preferred_width=loaded.window_width,
        )

    def assign_series_to_cell(
        self,
        dataset_id: str,
        *,
        cell_id: Optional[int] = None,
    ) -> ViewportFrame:
        target_cell = self.active_cell_id() if cell_id is None else int(cell_id)
        if target_cell is None:
            raise ValueError("No active viewport is selected")
        if not self.navigation.is_cell_visible(target_cell):
            raise ValueError("Select a visible viewport before assigning a series")

        context = self.assignment_context(dataset_id)
        self.navigation.assign_series(target_cell, context["series_index"], context=context,
                                      reason="controller series assignment")
        descriptor = self.imaging.series_by_id(dataset_id)
        self._emit(ViewerEvent(topic="series_assigned", cell_id=target_cell, payload={
            **context, "slice_index": context["slice"], "description": descriptor.description}))
        frame = self.viewport_frame(target_cell)
        if frame is None:
            raise RuntimeError("Series assignment did not produce a viewport frame")
        return frame

    def notify_presentation_changed(self):
        self._emit(ViewerEvent(topic="presentation_changed"))

    def require_presentation_transition(self):
        """Do not implicitly discard an in-progress edit when replacing views."""
        if (self.segmentation.stroke is not None or self.segmentation.contour_draft is not None
                or self.measurements.draft is not None or self.vascular.editing is not None):
            raise ValueError("Finish or cancel the current edit before changing workspace views.")

    def load_fusion_triplet(self, fusion_id, *, preserve_presentation=False):
        """Prepare all three contexts, then publish a single Nav2 presentation."""
        from piriview.navigation.service import NavigationService
        self.require_presentation_transition()
        descriptor = self.imaging.fusion_descriptor(fusion_id)
        if descriptor is None:
            raise ValueError("Select an existing Fusion series.")
        self.imaging.validate_fusion_pair(descriptor.base_dataset_id, descriptor.overlay_dataset_id)
        if self.imaging.coordinate_transform(descriptor.overlay_dataset_id, descriptor.base_dataset_id) is None:
            raise ValueError("Fusion sources have no approved alignment. Review the Fusion series first.")
        contexts = [self.assignment_context(identity) for identity in
                    (descriptor.dataset_id, descriptor.base_dataset_id, descriptor.overlay_dataset_id)]
        # Masking replaces three identities, including currently hidden cells,
        # without changing the user's layout, active cell or explicit Sync choice.
        if preserve_presentation:
            staged = NavigationService.from_workspace(self.navigation.workspace_snapshot(),
                                                       self.navigation.cell_count)
        else:
            staged = NavigationService(self.navigation.cell_count)
            staged.set_visible_cells((0, 1, 2))
            staged.select_cell(0)
        sync = staged.scroll_sync()
        for cell, context in enumerate(contexts):
            staged.assign_series(cell, context["series_index"], context)
        if preserve_presentation:
            for cell in sync.cell_ids:
                staged.set_scroll_sync_member(cell, True)
            staged.set_scroll_sync_enabled(sync.enabled)
        self.navigation.adopt_workspace(staged, preserve_presentations=True)

    def assignment_context(self, dataset_id):
        """Build defaults without moving a cell; callers can validate a transaction."""
        descriptor = self.imaging.series_by_id(dataset_id)
        if descriptor is None:
            raise KeyError(f"Unknown dataset id: {dataset_id}")

        series_index = self.imaging.series_index_by_id(dataset_id)
        if series_index is None:
            raise KeyError(f"Dataset is not in the active catalog: {dataset_id}")

        loaded = self.imaging.load_reference(dataset_id)
        initial_slice = max(0, loaded.slice_count // 2)
        initial_indices = getattr(loaded, 'masked_metadata', None) or {}
        initial_indices = initial_indices.get('display_defaults', {}).get('initial_indices')
        if initial_indices:
            initial_slice = initial_indices[0]
        window_center, window_width = self._loaded_display_window(loaded)
        context = {
            "dataset_id": descriptor.dataset_id,
            "modality": loaded.modality,
            "series_index": int(series_index),
            "orientation": "axial",
            "slice": initial_slice,
            "orientation_indices": {"axial": initial_slice},
            "slice_count": loaded.slice_count,
            "window_center": window_center,
            "window_width": window_width,
        }
        if initial_indices:
            context['orientation_indices'] = dict(zip(('axial','coronal','sagittal'), initial_indices))
        if is_pet_modality(loaded.modality):
            low, high = default_pet_range(loaded.volume)
            context.update(pet_min=low, pet_max=high, pet_colormap=PetColormap.HOT.value)
        if isinstance(descriptor, FusionSeriesDescriptor):
            context.update(series_kind="fusion", modality=descriptor.modality,
                window_center=descriptor.window_center, window_width=descriptor.window_width,
                pet_min=descriptor.pet_display.minimum, pet_max=descriptor.pet_display.maximum,
                pet_colormap=descriptor.pet_display.colormap.value, fusion_display=asdict(descriptor.display))
        return context

    def series_thumbnail_requests(self):
        from piriview.app.series_thumbnails import ThumbnailRequest
        result = []
        masks = {mask.native_view_id: mask for mask in self.segmentation.maps()}
        for descriptor in self.imaging.series():
            fusion = self.imaging.fusion_descriptor(descriptor.dataset_id)
            mask = masks.get(descriptor.dataset_id)
            result.append(ThumbnailRequest(descriptor,
                (self.imaging.catalog_revision, self.imaging.alignment_revision if fusion else 0,
                 self.segmentation.revision if mask else 0),
                self.imaging.reference_dataset(descriptor.dataset_id),
                self.imaging.loaded_dataset(fusion.overlay_dataset_id) if fusion else None,
                self.imaging.coordinate_transform(fusion.overlay_dataset_id, fusion.base_dataset_id) if fusion else None,
                mask))
        return tuple(result)

    def slice_metadata_for_cell(self, cell_id: int) -> str:
        """Copy only an unambiguous, already-loaded source slice from a Batch case."""
        if cell_id in self.derived_views:
            raise ValueError('A derived view is not an original image slice')
        from piriview.app.slice_metadata import serialize_slice_metadata
        from piriview.imaging.models import LoadedImageDataset

        if not self.navigation.is_cell_visible(cell_id):
            raise ValueError("The Collage cell is hidden")
        state = self.navigation.state(cell_id)
        context = self.navigation.context(cell_id) or {}
        source_id = str(context.get("dataset_id", ""))
        if not state.assigned or not source_id:
            raise ValueError("Assign a source image to this Collage cell")
        if self.imaging.fusion_descriptor(source_id) is not None:
            raise ValueError("Fusion cells have multiple source images; select a source image cell")
        if state.orientation not in ("axial", "coronal", "sagittal") or state.oblique is not None:
            raise ValueError("Copy slice metadata supports source-aligned orthogonal slices only")
        if self.navigation.slab_settings(cell_id).mode != SlabMode.OFF:
            raise ValueError("Disable slab projection to identify one source slice")
        image = self.imaging.loaded_dataset(source_id)
        if not isinstance(image, LoadedImageDataset) or image.mpr_geometry is None:
            raise ValueError("This source image has no validated regular 3D geometry")
        store = self.batch.store
        if store is None:
            raise ValueError("Open the source case in Batch Workspace to copy portable case metadata")
        matches = [(case, binding) for case in store.catalogue.cases
                   for binding in case.bindings if binding.dataset_id == source_id]
        if len(matches) != 1:
            raise ValueError("The source image must identify exactly one Batch case")
        case, binding = matches[0]
        if state.slice_index is None:
            raise ValueError("No source slice is selected")
        return serialize_slice_metadata(image, case_id=case.case_id,
            case_name=case.name, image_id=binding.channel_id,
            content_sha256=binding.content_id, axis=state.orientation,
            index=int(state.slice_index))

    def viewport_frame(self, cell_id: int, *, max_dimension: int | None = None) -> Optional[ViewportFrame]:
        if cell_id in self.derived_views:
            return None
        state = self.navigation.state(cell_id)
        if not state.assigned:
            return None

        context = self.navigation.context(cell_id) or {}
        dataset_id = str(context.get("dataset_id", "") or "")
        if not dataset_id:
            return None

        loaded = self.imaging.reference_dataset(dataset_id)
        if loaded is None:
            return None

        oblique = state.oblique
        if oblique is not None and max_dimension is not None:
            from piriview.imaging.oblique import preview_stack
            oblique = preview_stack(oblique, max_dimension)
        slice_index = 0 if state.slice_index is None else int(state.slice_index)
        count = self.imaging.plane_count(dataset_id, state.orientation, oblique)
        slice_index = max(0, min(slice_index, count - 1))
        plane = self.imaging.plane(dataset_id, state.orientation, slice_index, oblique)
        slab = None
        settings = self.navigation.slab_settings(cell_id)
        if settings.mode != SlabMode.OFF:
            projection = self.imaging.slab_plane(dataset_id, state.orientation, slice_index, settings, oblique)
            plane, slab = projection.plane, projection.extent

        window_center = state.window_center
        window_width = state.window_width
        if window_center is None or window_width is None or window_width <= 0:
            window_center, window_width = self._loaded_display_window(loaded)

        fusion = self.imaging.fusion_descriptor(dataset_id)
        overlay = self.imaging.loaded_dataset(fusion.overlay_dataset_id) if fusion else None
        return ViewportFrame(
            dataset_id=dataset_id,
            modality=fusion.modality if fusion else loaded.modality,
            description=fusion.description if fusion else loaded.description,
            slice_index=slice_index,
            slice_count=plane.slice_count,
            pixels=plane.pixels,
            window_center=window_center,
            window_width=window_width,
            invert_grayscale=loaded.invert_grayscale,
            orientation=plane.orientation,
            orientation_label=plane.label,
            pixel_spacing=plane.pixel_spacing,
            geometry=plane.geometry,
            pet_display=self.navigation.pet_display(cell_id) if overlay is not None or is_pet_modality(loaded.modality) else None,
            pet_units=scalar_value_units(overlay) if overlay is not None else loaded.pet_units.label if is_pet_modality(loaded.modality) else "",
            fusion_display=self.navigation.fusion_display(cell_id) if fusion else None,
            overlay_pixels=self.imaging.fusion_overlay(dataset_id, state.orientation, slice_index, settings, oblique) if fusion else None,
            overlay_invert=overlay.invert_grayscale if overlay is not None else False,
            slab=slab,
            image_kind=loaded.kind if isinstance(loaded, GridReference) else ImageKind.SCALAR,
            color_pixels=loaded.color_frames[slice_index] if isinstance(loaded, GridReference) and loaded.color_frames is not None else None,
            label_planes=self.segmentation.planes(self.imaging.reference_id(dataset_id), plane.geometry, plane.pixels.shape,
                self.imaging.image_coordinate_mapping, display=(self.segment_display_provider(
                    self.imaging.reference_id(dataset_id)) if self.segment_display_provider else None)),
            excluded_background=bool(getattr(loaded,'masked_metadata',None)),
        )

    def apply_oblique_contexts(self, contexts, target_cell_id):
        self.navigation.apply_contexts(contexts, reason="apply oblique MPR")
        self.select_cell(target_cell_id)
        self._emit(ViewerEvent(topic="navigation_changed", cell_id=target_cell_id,
                               payload={"changed_cells": tuple(contexts)}))

    def set_fusion_display(self, cell_id: int, display: FusionDisplay) -> None:
        if not self.navigation.is_cell_visible(cell_id):
            return
        self.navigation.set_fusion_display(cell_id, display)
        self._emit(ViewerEvent(topic="display_changed", cell_id=cell_id))

    def set_curtain_position(self, cell_id: int, dataset_id: str, position: float) -> None:
        context = self.navigation.context(cell_id) or {}
        if context.get("dataset_id") != dataset_id or context.get("series_kind") != "fusion":
            return
        self.set_fusion_display(cell_id, replace(self.navigation.fusion_display(cell_id), curtain_position=position))

    def fusion_changed(self) -> None:
        self._emit(ViewerEvent(topic="fusion_changed"))

    def slab_available(self, cell_id: int) -> bool:
        if cell_id in self.derived_views:
            return False
        if not self.navigation.is_cell_visible(cell_id):
            return False
        state = self.navigation.state(cell_id)
        dataset_id = str((self.navigation.context(cell_id) or {}).get("dataset_id", ""))
        loaded = self.imaging.reference_dataset(dataset_id)
        return state.assigned and isinstance(loaded, LoadedImageDataset) and loaded.mpr_geometry is not None

    def set_slab(self, cell_id: int, settings: SlabSettings) -> bool:
        if cell_id in self.derived_views:
            return False
        if not self.navigation.is_cell_visible(cell_id) or not self.navigation.state(cell_id).assigned:
            return False
        if not isinstance(settings, SlabSettings):
            raise TypeError("Slab settings must be typed and validated")
        if settings.mode != SlabMode.OFF and not self.slab_available(cell_id):
            raise ValueError("Slab needs a validated regular volume. " + self.mpr_unavailable_reason(cell_id))
        if self.navigation.slab_settings(cell_id) == settings:
            return False
        self.navigation.set_slab_settings(cell_id, settings)
        self._emit(ViewerEvent(topic="slab_changed", cell_id=cell_id))
        return True

    def set_pet_display_range(self, cell_id: int, minimum: float, maximum: float) -> bool:
        if not self.navigation.is_cell_visible(cell_id):
            return False
        frame = self.viewport_frame(cell_id)
        if frame is None or frame.pet_display is None:
            return False
        self.navigation.set_pet_display(cell_id, replace(frame.pet_display, minimum=minimum, maximum=maximum))
        self._emit(ViewerEvent(topic="display_changed", cell_id=cell_id))
        return True

    def set_pet_colormap(self, cell_id: int, colormap: PetColormap) -> bool:
        if not self.navigation.is_cell_visible(cell_id):
            return False
        frame = self.viewport_frame(cell_id)
        if frame is None or frame.pet_display is None:
            return False
        self.navigation.set_pet_display(cell_id, replace(frame.pet_display, colormap=colormap))
        self._emit(ViewerEvent(topic="display_changed", cell_id=cell_id))
        return True

    def reset_pet_display_range(self, cell_id: int) -> bool:
        if not self.navigation.is_cell_visible(cell_id):
            return False
        frame = self.viewport_frame(cell_id)
        if frame is None or frame.pet_display is None:
            return False
        loaded = self.imaging.reference_dataset(frame.dataset_id)
        if loaded is None:
            return False
        fusion = self.imaging.fusion_descriptor(frame.dataset_id)
        if fusion:
            loaded = self.imaging.loaded_dataset(fusion.overlay_dataset_id)
            from piriview.rendering.fusion import overlay_range
            return self.set_pet_display_range(cell_id, *overlay_range(loaded.volume, frame.fusion_display.overlay_mode))
        return self.set_pet_display_range(cell_id, *default_pet_range(loaded.volume))

    def navigation_control_state(self, cell_id):
        adapter=self.derived_views.get(cell_id)
        if adapter is not None:
            state=getattr(adapter,'navigation_state',None)
            return state() if state else (0,0,None,None)
        if not self.navigation.is_cell_visible(cell_id):return 0,0,None,None
        frame=self.viewport_frame(cell_id)
        if frame is None:return 0,0,None,None
        return frame.slice_index,frame.slice_count,(self.imaging.catalog_revision,frame.dataset_id,frame.orientation),None

    def begin_navigation_gesture(self, cell_id):
        callback=getattr(self.derived_views.get(cell_id),'begin_navigation',None)
        if callback:callback()

    def end_navigation_gesture(self, cell_id):
        callback=getattr(self.derived_views.get(cell_id),'end_navigation',None)
        if callback:callback()

    def set_slice(self, cell_id: int, slice_index: int) -> None:
        draft=self.segment_tools.physical_draft()
        if draft is not None and draft.target.cell_id==cell_id:return
        if cell_id in self.derived_views:
            setter=getattr(self.derived_views[cell_id],'set_navigation_value',None)
            if setter:setter(int(slice_index))
            return
        if not self.navigation.is_cell_visible(cell_id):
            return
        state = self.navigation.state(cell_id)
        if not state.assigned:
            return
        requested = int(slice_index)

        context = self.navigation.context(cell_id) or {}
        dataset_id = str(context.get("dataset_id", "") or "")
        loaded = self.imaging.reference_dataset(dataset_id) if dataset_id else None
        if loaded is None:
            return
        count = self.imaging.plane_count(dataset_id, state.orientation, state.oblique)
        requested = max(0, min(requested, count - 1))

        source = DatasetSliceTarget(int(cell_id), state.orientation, requested, count, dataset_id)
        links = plan_scroll_sync(self.navigation, self.imaging, source)
        mapped = tuple(link.target for link in links
                       if link.target is not None and link.cell_id not in self.derived_views
                       and link.cell_id not in self.navigation.scroll_sync_targets(cell_id))
        moved = self.navigation.navigate_slice(source, mapped_targets=mapped, excluded_cells=tuple(self.derived_views))
        self._emit(
            ViewerEvent(
                topic="navigation_changed",
                cell_id=int(cell_id),
                payload={
                    "dataset_id": dataset_id,
                    "slice_index": requested,
                    "slice_count": count,
                    "changed_cells": moved,
                    "sync_skipped": tuple((link.cell_id, link.description) for link in links
                                          if link.target is None),
                },
            )
        )

    def step_slice(self, cell_id: int, delta: int) -> None:
        if not self.navigation.is_cell_visible(cell_id):
            return
        if cell_id in self.derived_views:
            self.derived_views[cell_id].step(delta)
            return
        if not self.navigation.is_cell_visible(cell_id):
            return
        state = self.navigation.state(cell_id)
        if not state.assigned:
            return
        current = 0 if state.slice_index is None else int(state.slice_index)
        self.set_slice(cell_id, current + int(delta))

    def set_scroll_sync_enabled(self, enabled: bool) -> None:
        self.navigation.set_scroll_sync_enabled(enabled)
        self._emit(ViewerEvent(topic="scroll_sync_changed"))

    def scroll_sync_links(self, cell_id: int) -> tuple[ScrollSyncLink, ...]:
        """Current directional matching status for controls; never aligns views."""
        if not self.navigation.is_cell_visible(cell_id):
            return ()
        state = self.navigation.state(cell_id)
        dataset_id = str((self.navigation.context(cell_id) or {}).get("dataset_id", ""))
        if not state.assigned or not dataset_id or state.slice_index is None:
            return ()
        count = self.imaging.plane_count(dataset_id, state.orientation, state.oblique)
        source = DatasetSliceTarget(cell_id, state.orientation, state.slice_index, count, dataset_id)
        return plan_scroll_sync(self.navigation, self.imaging, source)

    def set_scroll_sync_member(self, cell_id: int, included: bool) -> None:
        if not self.navigation.is_cell_visible(cell_id):
            return
        self.navigation.set_scroll_sync_member(cell_id, included)
        self._emit(ViewerEvent(topic="scroll_sync_changed", cell_id=cell_id))

    def change_view(self, cell_id: int, action: str, x: float = 0.0, y: float = 0.0, steps: float = 0.0) -> bool:
        """Screen transform only: no image extraction or spatial navigation."""
        if not self.navigation.is_cell_visible(cell_id):
            return False
        if action in ("rotate", "rotate_set"):
            if cell_id not in self.derived_views and not self.navigation.state(cell_id).assigned:return False
            adapter = self.derived_views.get(cell_id)
            identity = adapter.display_identity if adapter is not None else None
            angle = self.navigation.display_rotation(cell_id, identity)
            if self.navigation.set_display_rotation(cell_id, x + (angle if action == "rotate" else 0.), identity):
                self._emit(ViewerEvent(topic="view_transform_changed", cell_id=cell_id))
            return True
        if cell_id in self.derived_views:
            return self.derived_views[cell_id].change_view(action,x,y,steps)
        if not self.navigation.is_cell_visible(cell_id) or not self.navigation.state(cell_id).assigned:
            return False
        self.navigation.change_view(cell_id, action, x, y, steps)
        self._emit(ViewerEvent(topic="view_transform_changed", cell_id=cell_id))
        return True

    def window_level_for_cell(self, cell_id: int) -> Optional[tuple[float, float]]:
        if cell_id in self.derived_views:
            return self.derived_views[cell_id].window_level
        state = self.navigation.state(cell_id)
        if (
            not state.assigned
            or state.window_center is None
            or state.window_width is None
            or state.window_width <= 0
        ):
            return None
        return float(state.window_center), float(state.window_width)

    def is_ct_cell(self, cell_id: int) -> bool:
        frame = self.viewport_frame(cell_id)
        return frame is not None and (str(frame.modality).upper() == "CT" or frame.fusion_display is not None)

    def window_level_available(self, cell_id: int) -> bool:
        if cell_id in self.derived_views:
            return True
        frame = self.viewport_frame(cell_id)
        return frame is not None and (self.is_ct_cell(cell_id) or frame.modality == "IMAGE")

    def set_window_level(
        self,
        cell_id: int,
        center: float,
        width: float,
        *,
        reason: str = "controller window/level",
    ) -> bool:
        """Set W/L on one scalar display; label and RGB data are not intensities."""

        cell_id = int(cell_id)
        if not self.navigation.is_cell_visible(cell_id):
            return False
        if cell_id in self.derived_views:
            return self.derived_views[cell_id].set_window(center,width)
        if not self.navigation.is_cell_visible(cell_id):
            return False
        frame = self.viewport_frame(cell_id)
        if frame is None or not self.window_level_available(cell_id):
            return False

        state = self.navigation.set_window_level(
            cell_id,
            float(center),
            float(width),
            reason=reason,
            minimum_width=self._window_minimum(cell_id),
        )
        self._emit(
            ViewerEvent(
                topic="display_changed",
                cell_id=cell_id,
                payload={
                    "dataset_id": frame.dataset_id,
                    "window_center": state.window_center,
                    "window_width": state.window_width,
                },
            )
        )
        return True

    def adjust_window_level(
        self,
        cell_id: int,
        delta_x: float,
        delta_y: float,
        *,
        sensitivity: float = 2.0,
    ) -> bool:
        """Apply incremental donor-compatible W/L drag deltas to one CT cell."""

        current = self.window_level_for_cell(cell_id)
        if current is None or not self.window_level_available(cell_id):
            return False

        center, width = current
        minimum = self._window_minimum(cell_id)
        scale = float(sensitivity) if minimum == 1. else width/256
        new_width = max(minimum, width + float(delta_x) * scale)
        new_center = center - float(delta_y) * scale
        return self.set_window_level(
            cell_id,
            new_center,
            new_width,
            reason="viewport W/L drag",
        )

    def _window_minimum(self, cell_id):
        context = self.navigation.context(cell_id) or {}
        source = self.imaging.reference_dataset(context.get('dataset_id', ''))
        metadata=getattr(source,'masked_metadata',None) or {}
        width=metadata.get('display_defaults',{}).get('window_width',1.)
        return (1e-9 if metadata and (source.modality.strip().upper()!='CT' or width<1.) else 1.)

    def apply_ct_window_preset(self, cell_id: int, preset_name: str) -> bool:
        """Apply display values, including to generic files, without inferring HU."""
        if not self.window_level_available(cell_id):
            return False
        preset = ct_window_preset(preset_name)
        return self.set_window_level(
            cell_id,
            preset.center,
            preset.width,
            reason=f"CT preset {preset.name}",
        )

    def reset_window_level(self, cell_id: int) -> bool:
        if cell_id in self.derived_views:
            return self.derived_views[cell_id].reset_window()
        cell_id = int(cell_id)
        frame = self.viewport_frame(cell_id)
        if frame is None or not self.window_level_available(cell_id):
            return False

        loaded = self.imaging.reference_dataset(frame.dataset_id)
        if loaded is None:
            return False

        center, width = self._loaded_display_window(loaded)
        return self.set_window_level(
            cell_id,
            center,
            width,
            reason="reset DICOM/default window",
        )

    def available_orientations(self, cell_id: int) -> tuple[str, ...]:
        if cell_id in self.derived_views:
            return ()
        context = self.navigation.context(cell_id)
        if not context or not context.get("dataset_id"):
            return ()
        native = self.imaging.available_orientations(str(context["dataset_id"]))
        return native + (("oblique",) if self.navigation.state(cell_id).oblique is not None else ())

    def crosshair_available(self, cell_id: int) -> bool:
        return self.navigation.is_cell_visible(cell_id) and len(self.available_orientations(cell_id)) >= 3

    def select_crosshair(self, cell_id: int, row: float, column: float) -> bool:
        """One explicit point maps visible same-series and coordinate-linked views."""
        if not self.crosshair_available(cell_id):
            return False
        frame = self.viewport_frame(cell_id)
        if frame is None:
            return False
        point = self.imaging.patient_from_pixel(
            frame.dataset_id, frame.orientation, frame.slice_index, row, column, self.navigation.state(cell_id).oblique,
        )
        if point is None:
            return False
        return self.navigate_to_patient_point(cell_id, frame.dataset_id, point)

    def clear_crosshair(self) -> None:
        self.navigation.clear_crosshair()
        self._emit(ViewerEvent(topic="crosshair_changed", payload={"changed_cells": ()}))

    def navigate_to_patient_point(self, cell_id, dataset_id, point) -> bool:
        """Navigate an original cell and its established spatial peers in LPS mm."""
        if cell_id is None or not self.crosshair_available(cell_id):return False
        if (self.navigation.context(cell_id) or {}).get('dataset_id')!=dataset_id:return False
        targets = []
        mapped_targets = []
        skipped = []
        for target_id in self.navigation.visible_cell_ids():
            if target_id in self.derived_views:
                continue
            state = self.navigation.state(target_id)
            context = self.navigation.context(target_id) or {}
            target_dataset = str(context.get("dataset_id", ""))
            if not state.assigned or self.imaging.spatial_pair_basis(dataset_id, target_dataset) is None:
                continue
            index = self.imaging.linked_nearest_slice(dataset_id, target_dataset, state.orientation, point, state.oblique)
            if index is None:
                if target_dataset == dataset_id:
                    return False
                skipped.append((target_id, "Selected point is outside target coverage"))
                continue
            count = self.imaging.plane_count(target_dataset, state.orientation, state.oblique)
            if target_dataset == dataset_id:
                targets.append(SliceTarget(target_id, state.orientation, index, count))
            else:
                mapped_targets.append(DatasetSliceTarget(target_id, state.orientation, index, count, target_dataset))
        moved = self.navigation.move_to_patient_point(
            CrosshairSelection(int(cell_id), dataset_id, point), tuple(targets),
            mapped_targets=tuple(mapped_targets),
        )
        self._emit(ViewerEvent(
            topic="crosshair_changed", cell_id=int(cell_id),
            payload={"changed_cells": moved, "crosshair_skipped": tuple(skipped)},
        ))
        return True

    def viewport_overlay(self, cell_id: int) -> ViewportOverlay:
        """Project read-only overlay data; this method never changes navigation."""
        if not self.navigation.is_cell_visible(cell_id):
            return ViewportOverlay()
        frame = self.viewport_frame(cell_id)
        if frame is None or not self.crosshair_available(cell_id):
            return ViewportOverlay()
        crosshair = None
        crosshair_assumed = False
        selection = self.navigation.crosshair()
        if selection is not None:
            crosshair = self.imaging.linked_crosshair_pixel(
                selection.dataset_id, frame.dataset_id, frame.orientation, frame.slice_index, selection.patient_point, self.navigation.state(cell_id).oblique,
            )
            crosshair_assumed = crosshair is not None and self.imaging.spatial_pair_basis(
                selection.dataset_id, frame.dataset_id) in (CoordinateBasis.USER_COORDINATES, CoordinateBasis.MANUAL_ALIGNMENT)
        locator = None
        source_id = self.navigation.locator_source_cell_id()
        if source_id is not None and source_id != int(cell_id):
            source = self.viewport_frame(source_id)
            if source is not None:
                line = self.imaging.linked_locator_line(
                    source.dataset_id, source.orientation, source.slice_index,
                    frame.dataset_id, frame.orientation, frame.slice_index,
                    self.navigation.state(source_id).oblique, self.navigation.state(cell_id).oblique,
                )
                if line is not None:
                    label = source.orientation_label
                    if source.dataset_id != frame.dataset_id:
                        label = f"{source.modality} {label}"
                    assumed = self.imaging.spatial_pair_basis(source.dataset_id, frame.dataset_id) in (CoordinateBasis.USER_COORDINATES, CoordinateBasis.MANUAL_ALIGNMENT)
                    source_stack = self.navigation.state(source_id).oblique
                    color_axis = ("axial", "coronal", "sagittal")[source_stack.base_axis] if source.orientation == "oblique" else source.orientation
                    locator = LocatorOverlay(line[0], line[1], color_axis, label, assumed)
        return ViewportOverlay(crosshair, locator, crosshair_assumed)

    def mpr_unavailable_reason(self, cell_id: int) -> str:
        context = self.navigation.context(cell_id)
        if not context or not context.get("dataset_id"):
            return "Assign a series to this viewport to use MPR."
        return self.imaging.mpr_unavailable_reason(str(context["dataset_id"]))

    def set_orientation(self, cell_id: int, orientation: str) -> bool:
        if cell_id in self.derived_views:
            return False
        if not self.navigation.is_cell_visible(cell_id):
            return False
        orientation = "oblique" if orientation == "oblique" else normalize_orientation(orientation)
        context = self.navigation.context(cell_id)
        if not context or not context.get("dataset_id"):
            return False
        # Validate geometry before touching Nav2; rejected switches leave the cell intact.
        count = self.imaging.plane_count(str(context["dataset_id"]), orientation, self.navigation.state(cell_id).oblique)
        self.navigation.set_orientation(
            cell_id,
            orientation,
            reason="controller set orientation",
            slice_count=count,
        )
        self._emit(
            ViewerEvent(
                topic="navigation_changed",
                cell_id=int(cell_id),
                payload={"orientation": str(orientation)},
            )
        )
        return True
