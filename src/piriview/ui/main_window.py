from __future__ import annotations

from dataclasses import replace
import sqlite3

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QMenu,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QInputDialog,
    QDialog,
    QFileDialog,
    QWidget, QVBoxLayout, QSplitter,
)

from piriview.app.controller import ViewerController
from piriview.core.events import ViewerEvent
from piriview.imaging.service import ImagingService
from piriview.navigation.service import NavigationService
from piriview.rendering import (
    preset_name_for_window,
)
from piriview.ui.window_geometry import restore_window_size
from piriview.ui.viewport import ViewportWidget
from piriview.ui.collage import CollageLayout, CollageWorkspace
from piriview.ui.fusion_window import FusionWindow
from piriview.ui.oblique_window import ObliqueWindow
from piriview.ui.frame_display import frame_pixels
from piriview.core.slab import SlabSettings
from piriview.ui.series_details import SeriesDetailsDialog, SeriesListWidget
from piriview.ui.coordinate_links import show_coordinate_links
from piriview.imaging.file_models import ImageKind
from piriview.ui.import_dialog import ImportReviewDialog
from piriview.ui.import_dialog import ImportPreviewDialog
from piriview.ui.segment_associations import AssociationDialog
from piriview.ui.background import run_import_task, run_batch_task
from piriview.ui.segmentation_controls import SegmentationControls
from piriview.ui.palettes import ToolPalettePanel, VISIBLE_CT_PRESETS
from piriview.ui.viewer_toolbar import ViewerToolbar
from piriview.ui.identity_bar import IdentityBar
from piriview.ui.measurements import MeasurementPresenter
from piriview.app.identity import cell_identity
from piriview.ui.theme import application_theme
from piriview.rendering.overlays import ViewportOverlay
from piriview.rendering.annotations import edge_labels
from piriview.preferences import PreferencesService
from piriview.ui.preferences_dialog import PreferencesDialog
from piriview.ui.icons import symbol_icon
from piriview.core.workspace import WorkspacePresentation
from piriview.ui.project_actions import ProjectActions
from piriview.ui.viewer_status import ViewerStatus
from piriview.core.provenance import UserIdentity
from piriview.ai.registry import LocalModelRegistry
from piriview.ui.ai_models import AIModelManagerDialog, AIModelPalette
from piriview.ai.contracts import PortKind
from piriview.ai.workflows import SelectedInput


class MainWindow(QMainWindow):
    """Thin shell: construct widgets, connect signals, delegate behavior."""
    logout_requested = Signal()

    def __init__(
        self,
        preferences: PreferencesService | None = None,
        user: UserIdentity | None = None,
        *,
        ai_registry: LocalModelRegistry | None = None,
        ai_runtime=None,
        local_profiles=None,
        resolve_team_account=None,
        legacy_unlock=None,
        legacy_migrate=None,
        invitation_claim=None,
        verify_pending_assignment=None,
        assignment_workspace_root=None,
        runtime_factory=None,
        connect_account=None,
    ):
        super().__init__()
        self.connect_account = connect_account
        self.setWindowTitle("PiriView — Local workspace" if user and user.device_local else "PiriView")
        self.resize(1280, 800)

        self.navigation = NavigationService(cell_count=4)
        self.imaging = ImagingService()
        self.controller = ViewerController(self.navigation, self.imaging, preferences, user=user)
        self.local_profiles = local_profiles or (lambda: (self.controller.current_user,))
        self.resolve_team_account = resolve_team_account
        self.legacy_unlock = legacy_unlock
        self.legacy_migrate = legacy_migrate
        self.invitation_claim = invitation_claim
        self.verify_pending_assignment = verify_pending_assignment
        self.assignment_workspace_root = assignment_workspace_root
        self.assignment_dialog = None
        self._runtime_factory = runtime_factory
        self._departure_reviewed = False
        from piriview.ui.statistics_worker import StatisticsWorker
        self.statistics_worker = StatisticsWorker(self.controller.statistics, self)
        self.ai_registry = ai_registry
        self.ai_runtime = ai_runtime
        from piriview.ai.engine import create_engine_registry
        from piriview.ai.training.service import TrainingExecutionService
        self.ai_engines = create_engine_registry(ai_runtime)
        self.ai_training = TrainingExecutionService(ai_runtime, engine_registry=self.ai_engines)
        self.ai_experiment_dialog = None
        if ai_runtime is not None:
            self.imaging.add_catalog_barrier(ai_runtime.invalidate_predictions)
        self.controller.subscribe(self._on_viewer_event)

        application_theme().apply(self.controller.user_preferences().theme)
        self._build_menu()

        root = QWidget(self)
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.identity_bar = IdentityBar()
        layout.addWidget(self.identity_bar)
        self.main_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.main_splitter.setObjectName("workspaceSplitter")
        self.main_splitter.setHandleWidth(8)
        self.main_splitter.setChildrenCollapsible(False)
        self.main_splitter.setStyleSheet("QSplitter#workspaceSplitter::handle { background: palette(mid); }")
        layout.addWidget(self.main_splitter, 1)

        self.series_list = SeriesListWidget()
        self.series_list.setMinimumWidth(90)
        self.series_list.addItem("No dataset loaded yet")
        self.series_list.itemActivated.connect(self._activate_series_item)
        self.series_list.remove_requested.connect(self._remove_series)
        self.series_list.details_requested.connect(self._show_series_details)
        self.series_list.calibration_requested.connect(self._review_series_calibration)
        self.series_list.fusion_edit_requested.connect(self._show_fusion)
        self.series_list.segmentation_requested.connect(self._open_segmentation_reference)
        self.series_list.masked_export_requested.connect(self._export_masked_result)
        self.main_splitter.addWidget(self.series_list)

        self.viewports: list[ViewportWidget] = []
        for cell_id in range(4):
            viewport = ViewportWidget(cell_id, external_controls=True)
            viewport.set_overlay_colors(self.controller.user_preferences().overlay_colors)
            viewport.view_requested.connect(self.controller.change_view)
            viewport.rotation_guard = lambda: not (self.controller.measurements.draft is not None
                or self.controller.vascular.draft is not None or self.controller.vascular.editing is not None
                or self.controller.segment_tools.physical_draft() is not None)
            viewport.maximize_requested.connect(self._toggle_cell_maximized)
            viewport.activated.connect(self.controller.select_cell)
            viewport.slice_menu_requested.connect(self._slice_context_menu)
            viewport.slice_step.connect(self.controller.step_slice)
            viewport.slice_scrollbar.slice_requested.connect(self.controller.set_slice)
            viewport.slice_scrollbar.sliderPressed.connect(lambda cell=cell_id:self.controller.begin_navigation_gesture(cell))
            viewport.slice_scrollbar.sliderReleased.connect(lambda cell=cell_id:self.controller.end_navigation_gesture(cell))
            viewport.window_level_delta.connect(self._adjust_window_level)
            viewport.crosshair_requested.connect(self.controller.select_crosshair)
            viewport.curtain_requested.connect(self.controller.set_curtain_position)
            viewport.curtain_toggled.connect(self._curtain_toggled)
            self.viewports.append(viewport)
        self.workspace = CollageWorkspace(self.viewports)
        middle = QWidget()
        middle_layout = QHBoxLayout(middle)
        middle_layout.setContentsMargins(0, 0, 0, 0)
        middle_layout.setSpacing(0)
        middle_layout.addWidget(self.workspace, 1)
        self.main_splitter.addWidget(middle)

        self._build_tool_palettes()
        layout.insertWidget(1, self.viewer_toolbar)
        self.main_splitter.addWidget(self.tool_palettes)
        self.main_splitter.setStretchFactor(1, 1)
        self.main_splitter.setSizes([170, 810, 300])
        self.main_splitter.handle(2).setToolTip("Drag to resize the tools panel")
        self.main_splitter.handle(2).setAccessibleName("Tools panel resize divider")
        self.viewer_toolbar.palettes_button.toggled.connect(self.tool_palettes.setVisible)

        from piriview.ui.workspaces import builtin_workspaces
        from piriview.ui.workspaces.base import WorkspaceContext
        from piriview.ui.workspaces.manager import WorkspaceManager
        from piriview.ui.workspaces.presentation import WorkspacePresentations
        self.workspace_presentations = WorkspacePresentations(self)
        self.workspace_manager = WorkspaceManager(
            builtin_workspaces(), self.viewer_toolbar.workspace_selector,
            WorkspaceContext(self._show_workspace_palette, self.view_controls.fit.click,
                             self.controller, tuple(self.viewports), self.project_actions.save,
                             self._activate_workspace_annotation_tool, lambda:self.measurement_presenter,
                             self.workspace_presentations.set_lung,
                             self.workspace_presentations.load_fusion,
                             self._review_lung_pair,
                             self.workspace_presentations.validate_transition,
                             self.workspace_presentations.current_fusion,
                             self.workspace_presentations.mask_volumes), self,
        )
        from piriview.ui.workspaces.palette import WorkspaceToolsPalette
        self.workspace_tools_palette = WorkspaceToolsPalette(
            self.workspace_manager, self.tool_palettes, self.viewer_toolbar.palettes_button, self,
        )
        self.workspace_manager.changed.connect(lambda _: self.viewer_toolbar.close_panels())
        self.workspace_manager.failed.connect(lambda message: self.statusBar().showMessage(message, 15000))
        self.controller.project_workspace_capture = self.workspace_presentations.capture

        self.viewer_status = ViewerStatus(self)

        self.statusBar().showMessage(
            "PiriView ready — open files or a directory, then double-click a series"
        )
        self.controller.select_cell(0)
        if self.controller.preferences.warning:
            self.statusBar().showMessage(self.controller.preferences.warning)

    def _activate_workspace_annotation_tool(self):
        self.controller.activate_annotation_tool('vascular')
        self.segment_presenter.disarm()
        self.measurement_presenter.restore_tool('none')

    def _activate_segmentation_tool(self):
        self.controller.activate_annotation_tool('segmentation')
        self.measurement_presenter.disarm()
        self.view_controls.pan_button.setChecked(False)
        self.wl_tool_button.setChecked(False)
        self.crosshair_tool_button.setChecked(False)

    def _show_workspace_palette(self, key: str) -> None:
        self.viewer_toolbar.palettes_button.setChecked(True)
        self.tool_palettes.select(key)

    def _build_tool_palettes(self) -> None:
        self.viewer_toolbar = ViewerToolbar(len(self.viewports), self)
        toolbar = self.viewer_toolbar
        self.tool_palettes = ToolPalettePanel()
        self.view_controls = toolbar.view_controls
        self.view_controls.requested.connect(self._change_view_presentation)
        self.view_controls.pan_toggled.connect(self._pan_tool_toggled)
        self.layout_buttons = toolbar.layout_buttons
        self.orientation_buttons = toolbar.orientation_buttons
        self.slab_controls = toolbar.slab_controls
        self.scroll_sync_controls = toolbar.scroll_sync_controls
        self.crosshair_tool_button = toolbar.crosshair_tool_button
        self.locator_checkbox = toolbar.locator_button
        self.crosshair_clear_button = toolbar.crosshair_clear_button
        self.wl_tool_button = toolbar.wl_tool_button
        self.wl_preset_combo = toolbar.display.wl_preset_combo
        self.wl_reset_button = toolbar.display.wl_reset_button
        self.pet_controls = toolbar.display.pet_controls
        self.display_controls = toolbar.display.display_controls
        self.layout_buttons.currentIndexChanged.connect(self._layout_changed)
        self.orientation_buttons.currentIndexChanged.connect(self._orientation_changed)
        toolbar.oblique_button.clicked.connect(self._show_oblique)
        self.slab_controls.changed.connect(self._slab_changed)
        self.scroll_sync_controls.enabled_changed.connect(self.controller.set_scroll_sync_enabled)
        self.scroll_sync_controls.member_changed.connect(self.controller.set_scroll_sync_member)
        self.scroll_sync_controls.coordinate_link_requested.connect(self._show_coordinate_links)
        self.crosshair_tool_button.toggled.connect(self._crosshair_tool_toggled)
        self.locator_checkbox.toggled.connect(self._refresh_overlays)
        self.crosshair_clear_button.clicked.connect(self.controller.clear_crosshair)
        self.wl_tool_button.toggled.connect(self._window_level_tool_toggled)
        self.wl_preset_combo.textActivated.connect(self._window_level_preset_changed)
        self.wl_reset_button.clicked.connect(self._reset_window_level)
        self.segment_controls = SegmentationControls()
        self.segment_controls.visibility_changed.connect(self.controller.set_segment_visible)
        self.segment_controls.associations_requested.connect(self._edit_segment_associations)
        self.segment_controls.prediction_details_requested.connect(self._show_prediction_details)
        self.tool_palettes.add_palette("segment", "Segmentation", self.segment_controls)
        self.measurement_presenter = MeasurementPresenter(self)
        self.tool_palettes.add_palette("measure", "Measure", self.measurement_presenter.panel)
        from piriview.ui.segment_editing import SegmentPresenter
        self.segment_presenter = SegmentPresenter(self)
        from piriview.ui.statistics_palette import StatisticsPalette
        self.statistics_palette = StatisticsPalette(self.controller, self.statistics_worker, self)
        self.tool_palettes.add_palette("stats", "Statistics", self.statistics_palette)
        from piriview.ui.assignment_palette import AssignmentPalette
        self.assignment_palette = AssignmentPalette(self)
        self.tool_palettes.add_palette('assignment', 'Assignment', self.assignment_palette)
        self.tool_palettes.set_assignment_active(False)
        self.fusion_palette = toolbar.fusion
        self.fusion_button = self.fusion_palette.create_button
        self.fusion_panel = self.fusion_palette.controls_panel
        self.fused_pet_controls = self.fusion_palette.pet_controls
        self.fusion_controls = self.fusion_palette.fusion_controls
        self.edit_alignment_button = self.fusion_palette.edit_alignment_button
        self.fusion_button.clicked.connect(lambda: self._show_fusion())
        from piriview.ui.mask_volume import show_mask_volume
        toolbar.mask_volume_button.clicked.connect(lambda: show_mask_volume(self))
        self.fusion_controls.changed.connect(self.controller.set_fusion_display)
        self.edit_alignment_button.clicked.connect(self._edit_active_fusion)
        self.fusion_palette.ct_button.clicked.connect(self._show_window_level_controls)
        for controls in (self.pet_controls, self.fused_pet_controls):
            controls.range_changed.connect(self.controller.set_pet_display_range)
            controls.colormap_changed.connect(self.controller.set_pet_colormap)
            controls.reset_requested.connect(self.controller.reset_pet_display_range)
        for key, title, description in (
            ("3d", "3D", ""),
            ("ai", "AI", ""),
        ):
            if key == "3d":
                from piriview.ui.three_d_controls import ThreeDControls
                self.three_d_controls = ThreeDControls(self.controller)
                self.tool_palettes.add_palette(key, title, self.three_d_controls)
            elif key == "ai":
                self.ai_palette = AIModelPalette(
                    self.ai_registry, self.controller.current_user.user_id, self, runtime_service=self.ai_runtime, imaging=self.imaging, controller=self.controller
                )
                self.tool_palettes.add_palette(key, title, self.ai_palette)
            else:
                self.tool_palettes.add_pending_palette(key, title, description)
        self.tool_palettes.add_palette('batch', 'Batch', self.batch_actions.review_palette)
        self.tool_palettes.set_batch_review_active(False)

    def _show_prediction_details(self, identity):
        from piriview.ui.prediction_details import show_prediction_details
        try:
            item, label = self.controller.segmentation.label(identity)
        except (KeyError, ValueError):
            return
        show_prediction_details(self, item, label)

    @property
    def tools_scroll(self):
        return self.tool_palettes.stack.currentWidget()

    def _build_menu(self) -> None:
        file_menu = self.menuBar().addMenu("&File")
        open_selection = QAction("Open…", self)
        open_selection.setShortcut("Ctrl+O")
        open_selection.triggered.connect(self._open_selection)
        file_menu.addAction(open_selection)
        self.project_actions = ProjectActions(self, file_menu)
        from piriview.ui.batch_workspace import BatchActions
        self.batch_actions = BatchActions(self, file_menu)
        self.open_assignment_action = QAction(symbol_icon('assignment'), 'Open Assignment…', self)
        self.open_assignment_action.setToolTip('Open your handout or review a package as a project Administrator')
        self.open_assignment_action.triggered.connect(self._open_assignment_handout)
        file_menu.addAction(self.open_assignment_action)
        settings_menu = self.menuBar().addMenu("&Settings")
        self.preferences_action = QAction(symbol_icon("preferences"), "Preferences…", self)
        self.preferences_action.setMenuRole(QAction.MenuRole.PreferencesRole)
        self.preferences_action.setToolTip("Application defaults: theme, crosshair and locator-plane colors")
        self.preferences_action.triggered.connect(self._show_preferences)
        settings_menu.addAction(self.preferences_action)
        ai_menu = self.menuBar().addMenu("&AI")
        self.ai_experiment_action = QAction(symbol_icon('ai'), 'AI Experiment…', self)
        self.ai_experiment_action.setToolTip('Import and inspect a portable Dataset independently of Batch Workspace')
        self.ai_experiment_action.triggered.connect(self._show_ai_experiment)
        ai_menu.addAction(self.ai_experiment_action)
        self.ai_inference_action = QAction(symbol_icon("ai"), "AI Inference…", self)
        self.ai_inference_action.triggered.connect(lambda: self.tool_palettes.select("ai"))
        ai_menu.addAction(self.ai_inference_action)
        self.ai_models_action = QAction(
            symbol_icon("ai"), "AI Models…", self
        )
        self.ai_models_action.setShortcut("Ctrl+Shift+A")
        self.ai_models_action.setToolTip(
            "Import, inspect and manage local AI model packages"
        )
        self.ai_models_action.triggered.connect(self._show_ai_model_manager)
        ai_menu.addAction(self.ai_models_action)
        self.ai_engines_action = QAction(symbol_icon("ai"), "AI Engines…", self)
        self.ai_engines_action.triggered.connect(self._show_ai_engines)
        ai_menu.addAction(self.ai_engines_action)
        account_menu = self.menuBar().addMenu("&Account")
        identity = QAction(symbol_icon("user"), self.controller.current_user.username, self)
        identity.setEnabled(False)
        identity.setToolTip(self.controller.current_user.session_label)
        account_menu.addAction(identity)
        local = self.controller.current_user.device_local
        logout = QAction(symbol_icon("user" if local else "logout"),
                         "Sign in for collaboration…" if local else "Sign out to local workspace", self)
        logout.setShortcut("Ctrl+Shift+L")
        logout.setToolTip(logout.text() + " (Ctrl+Shift+L)")
        logout.triggered.connect(self.switch_identity)
        account_menu.addAction(logout)
        from piriview.ui.help import add_help_menu
        self.help_menu = add_help_menu(self)

    def _show_ai_engines(self):
        from piriview.ui.ai_engines import AIEnginesDialog
        dialog = AIEnginesDialog(self.ai_engines, self)
        dialog.exec()
        dialog.deleteLater()

    def _show_ai_experiment(self):
        from piriview.ui.ai_experiment import AIExperimentDialog
        dialog = AIExperimentDialog(self, runtime_service=self.ai_runtime,
                                    execution_service=self.ai_training, open_engines=self._show_ai_engines,
                                    model_registry=self.ai_registry, open_models=self._show_ai_model_manager)
        self.ai_experiment_dialog = dialog
        try:
            dialog.exec()
        finally:
            self.ai_experiment_dialog = None
            dialog.deleteLater()

    def switch_identity(self):
        if self.controller.current_user.device_local:
            if self.connect_account:
                self.connect_account()
            return
        self.request_logout()

    def request_logout(self):
        if self.assignment_dialog is not None and not self.assignment_dialog.close():
            return
        if self.controller.batch.store is not None:
            if self.batch_actions.close_session() and self.controller.confirm_workspace_leave():
                self._departure_reviewed = True
                self.logout_requested.emit()
            return
        has_workspace = bool(self.controller.series_catalog() or self.controller.segmentation.maps()
                             or self.controller.measurements.records())
        if has_workspace:
            answer = QMessageBox.question(
                self, "Switch workspace", "Save the current workspace before switching identity?",
                QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard |
                QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel,
            )
            if answer == QMessageBox.StandardButton.Cancel:
                return
            if answer == QMessageBox.StandardButton.Save and not self.project_actions.save():
                return
        self._departure_reviewed = True
        self.logout_requested.emit()

    def _show_preferences(self):
        self.viewer_toolbar.close_panels()
        dialog = PreferencesDialog(self.controller.user_preferences(), self.controller.set_user_preferences,
                                   self, warning=self.controller.preferences.warning)
        dialog.exec()
        dialog.deleteLater()

    def _show_ai_model_manager(self):
        if self.ai_registry is None:
            QMessageBox.warning(
                self,
                "AI Model Manager unavailable",
                "The local AI model registry could not be opened. Restart PiriView "
                "and check access to the application configuration folder.",
            )
            return
        dialog = AIModelManagerDialog(
            self.ai_registry, self.controller.current_user.user_id, self,
            runtime_service=self.ai_runtime,
        )
        dialog.exec()
        dialog.deleteLater()

    def project_presentation(self):
        identity = self.series_list.selected_dataset_id()
        tool = ("pan" if self.view_controls.pan_button.isChecked() else "window_level" if self.wl_tool_button.isChecked()
                else "crosshair" if self.crosshair_tool_button.isChecked() else self.measurement_presenter.mode)
        # Vascular drawing tools are contextual editing intentions, not saved
        # Viewer tools. Committed paths/measurements remain in their services.
        if self.workspace_manager.active_id == 'vascular' and tool not in ('pan', 'window_level', 'crosshair'):
            tool = 'none'
        return WorkspacePresentation(**self.workspace.presentation(), **self.tool_palettes.presentation(),
            tool=tool, locator_planes=self.locator_checkbox.isChecked(), window_size=(self.width(), self.height()),
            selected_series_id=identity, series_scroll=self.series_list.verticalScrollBar().value(),
            palette_width=max(240, self.tool_palettes.width()))

    def restore_view_tools(self, state):
        """View controls follow their navigation domain; drafts are never restored."""
        self.segment_presenter.disarm()
        self.measurement_presenter.restore_tool(state.tool)
        for button, enabled in ((self.view_controls.pan_button, state.tool == "pan"),
                (self.wl_tool_button, state.tool == "window_level"), (self.crosshair_tool_button, state.tool == "crosshair"),
                (self.locator_checkbox, state.locator_planes)):
            button.blockSignals(True)
            button.setChecked(enabled)
            button.blockSignals(False)
        for viewport in self.viewports:
            viewport.set_pan_enabled(state.tool == "pan")

    def _restore_project_presentation(self, state, *, preserve_window=False):
        self.restore_view_tools(state)
        self.viewer_toolbar.close_panels()
        restore_window_size(self, state.window_size, preserve_window=preserve_window)
        def restore_panel_width():
            sizes = self.main_splitter.sizes()
            total = sum(sizes)
            # A collage can require more than 240 logical pixels. Asking Qt
            # for less silently rescales every splitter share, including an
            # otherwise feasible saved palette width. Reserve real minima and
            # let the series list shrink first when restoring the saved panel.
            def minimum(index, floor):
                widget = self.main_splitter.widget(index)
                return max(floor, widget.minimumWidth(), widget.minimumSizeHint().width())
            series_min = minimum(0, 0)
            canvas_min = minimum(1, 240)
            panel_min = minimum(2, 240)
            panel = min(state.palette_width, max(panel_min, total - series_min - canvas_min))
            series = min(sizes[0], max(series_min, total - canvas_min - panel))
            self.main_splitter.setSizes([series, max(canvas_min, total - series - panel), panel])
        restore_panel_width()
        self.workspace.restore_presentation(state)
        self.layout_buttons.blockSignals(True)
        self.layout_buttons.setCurrentIndex(self.layout_buttons.findData(self.workspace.mode))
        self.layout_buttons.blockSignals(False)
        self._refresh_series_list()
        for i in range(self.series_list.count()):
            if self.series_list.item(i).data(Qt.ItemDataRole.UserRole) == state.selected_series_id:
                self.series_list.setCurrentRow(i)
                break
        for viewport in self.viewports:
            viewport.clear_image()
            viewport.set_selected(viewport.cell_id == self.navigation.active_cell_id())
            self._refresh_viewport(viewport.cell_id)
        self._sync_viewport_controls()
        self._refresh_overlays()
        self.tool_palettes.restore_presentation(state)
        self.series_list.verticalScrollBar().setValue(state.series_scroll)
        # Layout events finalize scroll ranges on the next GUI turn. Drop a stale
        # callback if another import/load happens first.
        revision = self.imaging.catalog_revision
        workspace_id = self.workspace_manager.active_id
        def restore_scrolls():
            if self.imaging.catalog_revision == revision and self.workspace_manager.active_id == workspace_id:
                restore_panel_width()
                self.tool_palettes.restore_presentation(state)
                self.series_list.verticalScrollBar().setValue(state.series_scroll)
        QTimer.singleShot(0, restore_scrolls)

    def _open_selection(self):
        if self.assignment_dialog is not None:
            QMessageBox.information(self, 'Assignment active',
                'Close the Assignment Workspace before opening another image selection.')
            return
        try:
            self.controller.batch.require_inactive()
            dialog = ImportReviewDialog(self.controller, parent=self)
            dialog.exec()
            prepared = dialog.prepared
            dialog.deleteLater()
            if prepared is not None:
                self.controller.commit_import(prepared)
        except Exception as error:
            from piriview.core.events import WorkspaceChangeCancelled
            if not isinstance(error, WorkspaceChangeCancelled):
                QMessageBox.warning(self, "Could not open selection", str(error))

    def _review_lung_pair(self, background_id, overlay_id):
        self.controller.require_presentation_transition()
        self.imaging.validate_fusion_pair(background_id, overlay_id)
        dialog = FusionWindow(self.controller, self, background_id=background_id, overlay_id=overlay_id)
        try:
            accepted = dialog.exec() == QDialog.DialogCode.Accepted
            return dialog.result_descriptor if accepted else None
        finally:
            dialog.deleteLater()

    def _show_fusion(self, existing_id=None):
        self.viewer_toolbar.close_panels()
        dialog = FusionWindow(self.controller, self, existing_id=existing_id)
        dialog.exec()
        if dialog.result_descriptor is not None:
            self.statusBar().showMessage("Fused image ready — double-click its series entry to display it. CT and overlay settings remain independent in each cell.")
        dialog.deleteLater()

    def _edit_active_fusion(self):
        active = self.controller.active_cell_id()
        frame = self.controller.viewport_frame(active) if active is not None else None
        if frame is not None and frame.fusion_display is not None:
            self._show_fusion(frame.dataset_id)

    def _show_window_level_controls(self) -> None:
        self.viewer_toolbar.open_panel("display")

    def _edit_segment_associations(self, cell_id, segmentation_id):
        try:
            catalog = self.controller.segmentation_catalog()
            if not segmentation_id:
                if not catalog:
                    return
                if len(catalog) == 1:
                    segmentation_id = catalog[0][0]
                else:
                    names = [f"{index + 1}: {name}" for index, (_, name) in enumerate(catalog)]
                    selected, accepted = QInputDialog.getItem(self, "Choose segmentation", "Segmentation", names, 0, False)
                    if not accepted:
                        return
                    segmentation_id = catalog[names.index(selected)][0]
            session = self.controller.segment_association_session(cell_id, segmentation_id)
            def preview(associations):
                prepared = run_import_task(self, "Preparing associated image previews…", lambda: session.prepare(associations))
                window = ImportPreviewDialog(self.controller, prepared, self, association_review=True)
                window.exec()
                window.deleteLater()
            dialog = AssociationDialog(session.reference_name, session.labelmap.labels, session.options,
                session.labelmap.image_associations, self, preview=preview)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                run_import_task(self, "Updating segmentation associations…", lambda: session.prepare(dialog.selection))
                self.controller.apply_segment_associations(session, dialog.selection)
            dialog.deleteLater()
        except (ValueError, KeyError) as error:
            QMessageBox.warning(self, "Could not update associations", str(error))

    def _curtain_toggled(self, cell_id, dataset_id, enabled):
        context = self.navigation.context(cell_id) or {}
        if context.get("dataset_id") == dataset_id and context.get("series_kind") == "fusion":
            self.controller.set_fusion_display(cell_id, replace(self.navigation.fusion_display(cell_id), curtain_enabled=enabled))

    def _layout_changed(self, index: int) -> None:
        if index < 0:
            return
        mode = self.layout_buttons.itemData(index)
        self.workspace.set_layout(mode)
        self.controller.set_visible_cells(self.workspace.visible_cell_ids)

    def _toggle_cell_maximized(self, cell_id: int) -> None:
        if not self.navigation.is_cell_visible(cell_id):
            return
        self.controller.select_cell(cell_id)
        if self.workspace.toggle_maximized(cell_id):
            self.layout_buttons.blockSignals(True)
            self.layout_buttons.setCurrentIndex(self.layout_buttons.findData(self.workspace.mode))
            self.layout_buttons.blockSignals(False)
            self.controller.set_visible_cells(self.workspace.visible_cell_ids)

    def _review_series_calibration(self,dataset_id):
        from .statistics_clinical import review_series_calibration
        review_series_calibration(self.controller,dataset_id,self)

    def _show_series_details(self, dataset_id: str) -> None:
        report = self.controller.series_details_report(dataset_id)
        dialog = SeriesDetailsDialog(report, self)
        dialog.exec()
        dialog.deleteLater()

    def _show_coordinate_links(self) -> None:
        self.viewer_toolbar.close_panels()
        active = self.controller.active_cell_id()
        if active is not None:
            show_coordinate_links(self.controller, active, self)

    def _activate_series_item(self, item: QListWidgetItem) -> None:
        if self.workspace_manager.active_id == "lung":
            self.statusBar().showMessage("Choose sources in Volume Selection, then click Load Volumes.")
            return
        from piriview.ui.series_thumbnails import SEGMENTATION_ROLE,ANCHOR_ROLE
        if item.data(SEGMENTATION_ROLE):
            self._open_segmentation_reference(item.data(SEGMENTATION_ROLE),item.data(ANCHOR_ROLE));return
        dataset_id = item.data(Qt.ItemDataRole.UserRole)
        if not dataset_id:
            return

        try:
            self.controller.assign_series_to_cell(str(dataset_id))
        except Exception as error:
            QMessageBox.warning(
                self,
                "Could not display series",
                str(error),
            )

    def _refresh_series_list(self) -> None:
        from piriview.imaging.masked_results import masked_groups
        self.series_list.set_series(self.controller.series_thumbnail_requests(),masked_groups(self.imaging),
                                    self.controller.segmentation.maps())

    def _open_segmentation_reference(self,segmentation_id,anchor_id):
        try:
            mask=self.controller.segmentation.get(segmentation_id)
            self.controller.assign_series_to_cell(anchor_id)
            if mask.labels:self.controller.segment_tools.select(self.controller.active_cell_id(),
                (segmentation_id,mask.labels[0].value))
            self.viewer_toolbar.palettes_button.setChecked(True)
            self.tool_palettes.select('segment')
        except (ValueError,KeyError) as error:
            QMessageBox.warning(self,'Copied segmentation',str(error))

    def _export_masked_result(self,dataset_id):
        from piriview.ui.masked_export import show_masked_export
        show_masked_export(self.controller,dataset_id,self)

    def closeEvent(self, event):
        if self.assignment_dialog is not None and not self.assignment_dialog.close():
            event.ignore()
            return
        if not self.stop_ai_jobs():
            event.ignore()
            return
        if self.controller.batch.store is not None and not self.batch_actions.close_session():
            event.ignore()
            return
        if not self._departure_reviewed and not self.controller.confirm_workspace_leave():
            event.ignore()
            return
        self.workspace_manager.shutdown()
        self.statistics_worker.close()
        self.ai_palette.shutdown()
        self.three_d_controls.shutdown()
        self.series_list.thumbnails.cancel()
        self.measurement_presenter.worker.stop()
        self.controller.measurements.cancel()
        super().closeEvent(event)

    def _assignment_source_project(self, project_id):
        from piriview.batch.storage import BatchStore
        store = self.controller.batch.store
        if store is None or store.catalogue.definition.project_id != project_id:
            path, _ = QFileDialog.getOpenFileName(self,
                'Select the source Batch project for Administrator access', '',
                'PiriView Batch Workspace (*.piribatch)')
            if not path:
                return None
            store = BatchStore.open(path, user=self.controller.current_user)
        store.verify_current()
        store.require('admin', user=self.controller.current_user)
        if store.catalogue.definition.project_id != project_id:
            raise ValueError('Assignment belongs to another Batch project')
        return store

    def _open_assignment_handout(self):
        if self.controller.current_user.device_local:
            QMessageBox.information(self, "Protected assignment", "Sign in with the assigned account first.")
            return
        from piriview.batch.assignment_handout import (assignment_mode, inspect_handout,
            open_handout, open_handout_for_admin)
        from piriview.ui.assignment_workspace import AssignmentWorkspaceDialog
        path, _ = QFileDialog.getOpenFileName(self, 'Open Assignment', '',
                                              'PiriView Assignment (*.piriassignment)')
        if not path:
            return
        workspace = None
        adopted = False
        try:
            if assignment_mode(path) == 'return':
                from piriview.batch.assignment_return import inspect_return
                from piriview.ui.batch_assignments import AssignmentManagementWindow
                package = run_batch_task(self, 'Validating returned Assignment…',
                    lambda cancel: inspect_return(path, cancel))
                store = self._assignment_source_project(package.manifest['source_project_id'])
                if store is None:
                    return
                if self.controller.batch.active:
                    raise ValueError('End the active Batch review before opening a returned assignment')
                if self.assignment_dialog is not None and not self.assignment_dialog.close():
                    return
                if self.controller.batch.store is not store:
                    if not self.batch_actions.close_session():
                        return
                    self.controller.batch.attach(store)
                    store = self.controller.batch.store
                manager = AssignmentManagementWindow(store, self, resolve_account=self.resolve_team_account,
                    reload_store=lambda: self.controller.batch.reload_catalogue(permission='admin'))
                try:
                    manager.import_return(path)
                finally:
                    manager.deleteLater()
                    self.batch_actions.show()
                    self.batch_actions.refresh()
                return
            handout = run_batch_task(self, 'Validating Assignment handout…',
                lambda cancel: inspect_handout(path, cancel))
            binding = handout.manifest['recipient']
            store = self.controller.batch.store
            admin = bool(store and store.catalogue.definition.project_id ==
                handout.manifest['source_project_id'] and
                store.permits('admin', user=self.controller.current_user))
            if binding['kind'] == 'account' and binding['user_id'] != self.controller.current_user.user_id:
                store = self._assignment_source_project(handout.manifest['source_project_id'])
                if store is None:
                    return
                admin = True
            workspace = run_batch_task(self, 'Opening Assignment handout…',
                lambda cancel: open_handout_for_admin(path, self.controller.current_user, store, cancel)
                    if admin else open_handout(path, self.controller.current_user,
                        workspace_base=self.assignment_workspace_root,
                        verify_pending=self.verify_pending_assignment, cancel=cancel))
            if self.assignment_dialog is not None and not self.assignment_dialog.close():
                return
            if self.controller.batch.store is not None and not self.batch_actions.close_session():
                return
            has_workspace = bool(self.controller.series_catalog() or self.controller.segmentation.maps()
                                 or self.controller.measurements.records())
            if has_workspace:
                answer = QMessageBox.question(self, 'Open Assignment Workspace',
                    'Save the current project before opening this assignment?',
                    QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard |
                    QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel)
                if answer == QMessageBox.StandardButton.Cancel:
                    return
                if answer == QMessageBox.StandardButton.Save and not self.project_actions.save():
                    return
            self.controller.clear_workspace(reason='assignment opened')
            self.assignment_dialog = AssignmentWorkspaceDialog(self, workspace)
            adopted = True
            self.tool_palettes.set_assignment_active(True)
            self.project_actions.save_as_action.setEnabled(False)
            self.assignment_dialog.show()
        except Exception as error:
            QMessageBox.warning(self, 'Assignment not opened', str(error))
        finally:
            if workspace is not None and not adopted:
                workspace.close()

    def stop_ai_jobs(self) -> bool:
        if self.ai_experiment_dialog is not None and not self.ai_experiment_dialog.close():
            return False
        from piriview.ui.background import run_import_task
        try:
            run_import_task(self, "Stopping TRAIN execution…", self.ai_training.shutdown, title="Stop TRAIN")
        except Exception as error:
            QMessageBox.warning(self, "Cannot leave AI session", str(error))
            return False
        if self.ai_runtime is None:
            return True
        from piriview.ai.runtime import RuntimeError
        from piriview.ui.background import run_import_task
        try:
            run_import_task(self, "Stopping owned AI jobs…", self.ai_runtime.shutdown,
                            title="Stop AI jobs")
            return True
        except (RuntimeError, OSError) as error:
            QMessageBox.warning(self, "Cannot leave AI session", str(error))
            return False

    def switch_account_runtime(self, user_id: str) -> bool:
        """Keep AI job ownership aligned with the explicitly active project ID."""
        if self._runtime_factory is None:
            return True
        if not self.stop_ai_jobs():
            return False
        try:
            replacement = self._runtime_factory(user_id)
        except (OSError, ValueError, sqlite3.Error) as error:
            QMessageBox.warning(self, "AI runtime unavailable", str(error))
            return False
        if self.ai_runtime is not None:
            self.imaging.remove_catalog_barrier(self.ai_runtime.invalidate_predictions)
        self.ai_runtime = replacement
        from piriview.ai.engine import create_engine_registry
        from piriview.ai.training.service import TrainingExecutionService
        self.ai_engines = create_engine_registry(replacement)
        self.ai_training = TrainingExecutionService(replacement, engine_registry=self.ai_engines)
        self.imaging.add_catalog_barrier(replacement.invalidate_predictions)
        self.ai_palette.runtime_service = replacement
        if self.ai_palette.presenter is not None:
            self.ai_palette.presenter.profile_id = user_id
        return True

    @property
    def slice_slider(self):
        """Compatibility/readback alias: the selected cell's addressed control."""
        return self.viewports[self.controller.active_cell_id() or 0].slice_scrollbar

    def _slice_context_menu(self, cell_id: int, global_position) -> None:
        menu = QMenu(self)
        action = menu.addAction('Copy slice metadata')
        try:
            metadata = self.controller.slice_metadata_for_cell(cell_id)
        except ValueError as error:
            action.setEnabled(False)
            action.setToolTip(str(error))
            menu.setToolTipsVisible(True)
        else:
            action.triggered.connect(lambda: self._copy_slice_metadata(metadata))
        menu.exec(global_position)

    def _copy_slice_metadata(self, metadata: str) -> None:
        QApplication.clipboard().setText(metadata)
        self.statusBar().showMessage('Slice metadata copied', 3000)

    def _remove_series(self, identity):
        try:
            def check_renderer():
                if self.three_d_controls.process.poll().running:
                    raise ValueError('Close the detached 3D window before removing a series.')
            check_renderer()
            c = self.controller
            plan = c.plan_series_removal(identity)
            dependent = [c.imaging.series_by_id(i).description for i in plan.series if i != identity]
            lines = [f'Remove {plan.description} from this workspace?',
                     f'Collage cells to empty: {len(plan.affected_cells)}',
                     'Segmentations to remove: ' + (', '.join(m.name for m in plan.deleted_masks) or 'None'),
                     'Shared segmentations to preserve: ' + (', '.join(m.name for m in plan.shared_masks) or 'None')]
            if dependent:
                lines.append('Dependent series to remove: ' + ', '.join(dependent))
            if plan.paths or plan.annotations:
                lines.append(f'Affected measurements/ROIs: {plan.annotations}. Vessel paths and their views to remove: {plan.paths}.')
            if plan.deleted_masks or plan.shared_masks:
                lines.append('Edit history for affected segmentations will be cleared.')
            if plan.reset_scene:
                lines.append('The saved 3D scene selection will be cleared.')
            lines.append('Original source files stay on disk.')
            box = QMessageBox(self)
            box.setWindowTitle('Remove series')
            box.setTextFormat(Qt.TextFormat.PlainText)
            box.setText('\n'.join(lines))
            cancel = box.addButton(QMessageBox.StandardButton.Cancel)
            remove = box.addButton('Remove series', QMessageBox.ButtonRole.DestructiveRole)
            box.setDefaultButton(cancel)
            box.exec()
            if box.clickedButton() == remove:
                check_renderer()
                c.remove_series(plan)
        except ValueError as error:
            QMessageBox.warning(self, 'Remove series', str(error))

    def _refresh_viewport(self, cell_id: int) -> None:
        adapter = self.controller.derived_views.get(cell_id)
        if adapter is not None:
            adapter.present(self.viewports[cell_id])
            self.measurement_presenter.refresh_cell(cell_id)
            return
        frame = self.controller.viewport_frame(cell_id)
        viewport = self.viewports[int(cell_id)]
        if frame is None:
            viewport.clear_image()
            return

        viewport.set_view_transform(self.navigation.view_transform(cell_id), (frame.dataset_id, frame.orientation))
        viewport.set_fusion_state(frame.dataset_id, frame.orientation, frame.fusion_display)
        rendered = frame_pixels(frame)
        set_image = viewport.set_rgb_image if rendered.ndim == 3 else viewport.set_grayscale_image
        set_image(
            rendered, pixel_spacing=frame.pixel_spacing,
            info_text=(
                f"{frame.orientation_label} — {frame.modality or 'DICOM'} — "
                f"{frame.description or 'Unnamed series'} — {frame.slice_index + 1}/{frame.slice_count}"
                f"{self._display_text(frame)}"
            ),
        )
        identity = cell_identity(self.controller, cell_id)
        viewport.set_corner_details(
            f"{identity.patient_id} · {identity.modality}\n{frame.description or 'Unnamed series'}",
            f"{frame.orientation_label}\nImage {frame.slice_index + 1}/{frame.slice_count}",
            self._display_text(frame).removeprefix(" — ").replace(" · Overlay ", "\nOverlay ").replace(" — ", "\n"),
            edge_labels(frame.geometry), geometry=frame.geometry,
        )
        detail = ""
        if frame.slab is not None:
            slab = frame.slab
            detail = (f"{slab.sample_count} samples; "
                      f"sample-centre span {slab.sample_span_mm:g} mm. "
                      "Sync, crosshair and locators use the centre plane. "
                      "Projected features may lie elsewhere in the slab.")
        viewport.set_slab_text(self._slab_text(frame), detail)
        self.measurement_presenter.refresh_cell(cell_id)

    @staticmethod
    def _slab_text(frame) -> str:
        if frame.slab is None:
            return ""
        slab = frame.slab
        return (f"{slab.settings.mode.value} {slab.settings.thickness_mm:g} mm · "
                f"{slab.sample_count} planes" + (" · clipped" if slab.clipped else ""))

    def _slab_changed(self, cell_id: int, settings: SlabSettings) -> None:
        try:
            self.controller.set_slab(cell_id, settings)
        except (ValueError, TypeError) as error:
            QMessageBox.warning(self, "Slab unavailable", str(error))
        finally:
            self._sync_slab_controls()

    def _sync_slab_controls(self) -> None:
        active = self.controller.active_cell_id()
        settings = self.navigation.slab_settings(active) if active is not None else SlabSettings()
        available = active is not None and self.controller.slab_available(active)
        self.slab_controls.set_state(active, settings, available)

    @staticmethod
    def _display_text(frame) -> str:
        if frame.image_kind == ImageKind.SEGMENTATION:
            return " — labels only"
        if frame.image_kind == ImageKind.COLOR:
            return " — color image · pixel coordinates"
        if frame.fusion_display is not None:
            display = frame.fusion_display
            return (f" — CT WL {frame.window_center:g}/{frame.window_width:g} · Overlay "
                    f"{frame.pet_display.minimum:.4g}…{frame.pet_display.maximum:.4g} {frame.pet_units}\n{frame.pet_display.colormap.value} · "
                    + (f"{display.opacity:.0%}" if display.overlay_visible else "hidden"))
        if frame.pet_display is not None:
            display = frame.pet_display
            return (f" — {display.minimum:.6g}…{display.maximum:.6g} {frame.pet_units}"
                    f" — {display.colormap.value}")
        if frame.window_center is not None and frame.window_width is not None:
            return f" — WL {frame.window_center:g} / WW {frame.window_width:g}"
        return ""

    def _pan_tool_toggled(self, checked):
        if checked:
            self.segment_presenter.disarm()
            self.measurement_presenter.disarm()
            self.wl_tool_button.setChecked(False)
            self.crosshair_tool_button.setChecked(False)
        for viewport in self.viewports:
            viewport.set_pan_enabled(checked)

    def _sync_view_controls(self):
        active = self.controller.active_cell_id()
        adapter = self.controller.derived_views.get(active)
        assigned = active is not None and (adapter is not None or self.navigation.state(active).assigned)
        transform = adapter.transform if adapter is not None else self.navigation.view_transform(active) if assigned else None
        self.view_controls.set_state(active if assigned else None,transform)

    def _window_level_tool_toggled(self, checked: bool) -> None:
        if checked:
            self.segment_presenter.disarm()
            self.measurement_presenter.disarm()
            self.view_controls.pan_button.setChecked(False)
            self.crosshair_tool_button.setChecked(False)
        self._update_window_level_gesture_targets()
        if checked:
            self.statusBar().showMessage(
                "Window/Level active — left-drag a scalar image viewport"
            )

    def _update_window_level_gesture_targets(self) -> None:
        enabled = self.wl_tool_button.isChecked()
        for viewport in self.viewports:
            viewport.set_window_level_enabled(
                enabled and self.navigation.is_cell_visible(viewport.cell_id)
                and self.controller.window_level_available(viewport.cell_id)
            )

    def _sync_viewport_controls(self) -> None:
        self._sync_view_controls()
        self._sync_slab_controls()
        self._sync_orientation_controls()
        self._sync_window_level_controls()
        active = self.controller.active_cell_id()
        self.tool_palettes.set_target(active)
        self.viewer_toolbar.set_target(active)
        self.identity_bar.set_identity(cell_identity(self.controller, active))
        frame = self.controller.viewport_frame(active) if active is not None else None
        self.segment_controls.set_state(active, self.controller.segmentation_options(active)
            if frame is not None or active in self.controller.derived_views else ())
        self.segment_controls.associations_button.setEnabled(bool(self.controller.segmentation_catalog()))
        self.segment_presenter.refresh()
        for viewport in self.viewports:
            index,count,binding,tooltip=self.controller.navigation_control_state(viewport.cell_id)
            viewport.slice_scrollbar.set_state(viewport.cell_id,index,count,
                (binding,self.controller.active_cell_id()),tooltip)
        display = frame.pet_display if frame is not None else None
        self.pet_controls.set_state(active, display, frame.pet_units if frame else "")
        fused = frame is not None and frame.fusion_display is not None
        self.display_controls.setCurrentIndex(1 if display is not None and not fused else 0)
        self.fusion_palette.set_available(fused)
        self.fused_pet_controls.set_state(active, display if fused else None, frame.pet_units if fused else "")
        self.fused_pet_controls.colormap_combo.setEnabled(bool(fused and frame.fusion_display.overlay_mode == "pet"))
        self.fusion_controls.set_state(active, frame.fusion_display if fused else None)
        self._sync_crosshair_controls()
        self._refresh_scroll_sync_controls()
        self.measurement_presenter.refresh()
        self.three_d_controls.refresh_options()
        input_context = SelectedInput("No image selected.", None, None)
        if frame is not None:
            description = frame.description or frame.modality or "Selected image"
            is_segmentation = frame.image_kind == ImageKind.SEGMENTATION
            modality = str(frame.modality or "").strip().casefold()
            quantity = "ct_attenuation" if modality == "ct" else "image_intensity"
            unit = "HU" if modality == "ct" else (frame.pet_units or "unknown")
            input_context = SelectedInput(
                f"View {active + 1}: {description} "
                f"({frame.image_kind.value}, {frame.orientation_label})",
                PortKind.LABELMAP if is_segmentation else PortKind.IMAGE,
                3,
                None if is_segmentation else quantity,
                None if is_segmentation else unit,
                frame.geometry is not None,
            )
        self.ai_palette.set_input_context(input_context)

    def _refresh_scroll_sync_controls(self) -> None:
        state = self.navigation.scroll_sync()
        visible = self.navigation.visible_cell_ids()
        available = tuple(cell_id for cell_id in visible
                          if self.controller.viewport_frame(cell_id) is not None)
        links = {cell_id: self.controller.scroll_sync_links(cell_id) for cell_id in available}
        linked = tuple(sorted({value for cell_id, peers in links.items() for peer in peers
                               if peer.target is not None for value in (cell_id, peer.cell_id)}))
        details = tuple((cell_id, "\n".join(
            f"To View {peer.cell_id + 1}: {peer.description}" for peer in peers
        )) for cell_id, peers in links.items() if peers)
        blocked = next((peer.description for peers in links.values() for peer in peers
                        if peer.target is None), "")
        active = self.controller.active_cell_id()
        link_available = active is not None and bool(self.controller.coordinate_link_options(active))
        self.scroll_sync_controls.set_state(state, available, linked, visible=visible,
                                            details=details, blocked_reason=blocked,
                                            coordinate_link_available=link_available,
                                            user_linked=any(peer.coordinate_linked for peers in links.values() for peer in peers),
                                            names={i: cell_identity(self.controller, i).modality for i in available})
        for viewport in self.viewports:
            viewport.set_sync_membership(viewport.cell_id in state.cell_ids, state.enabled, viewport.cell_id in linked)

    def _change_view_presentation(self,cell_id,action,x,y,steps):
        if action == "fit": x = self.viewports[cell_id].image_label.fit_zoom()
        return self.controller.change_view(cell_id,action,x,y,steps)

    def _sync_crosshair_controls(self) -> None:
        active = self.controller.active_cell_id()
        available = active is not None and self.controller.crosshair_available(active)
        self.crosshair_tool_button.setEnabled(available)
        self.locator_checkbox.setEnabled(available)
        self.crosshair_clear_button.setEnabled(self.navigation.crosshair() is not None)
        for viewport in self.viewports:
            viewport.set_crosshair_enabled(
                self.crosshair_tool_button.isChecked() and self.controller.crosshair_available(viewport.cell_id)
            )

    def _crosshair_tool_toggled(self, checked: bool) -> None:
        if checked:
            self.segment_presenter.disarm()
            self.measurement_presenter.disarm()
            self.view_controls.pan_button.setChecked(False)
            self.wl_tool_button.setChecked(False)
            self.statusBar().showMessage("Crosshair active — click or drag to locate a point in same-series and linked PET/CT views")
        self._sync_crosshair_controls()
        self._refresh_overlays()

    def _refresh_overlays(self) -> None:
        show_crosshair = self.crosshair_tool_button.isChecked()
        show_locator = self.locator_checkbox.isChecked()
        for viewport in self.viewports:
            overlay = self.controller.viewport_overlay(viewport.cell_id) if show_crosshair or show_locator else ViewportOverlay()
            viewport.set_overlay(ViewportOverlay(
                overlay.crosshair if show_crosshair else None,
                overlay.locator if show_locator else None,
                overlay.crosshair_assumed if show_crosshair else False,
            ))

    def _sync_window_level_controls(self) -> None:
        active = self.controller.active_cell_id()
        scalar = active is not None and self.controller.window_level_available(active)

        self.wl_tool_button.setEnabled(scalar)
        self.wl_preset_combo.setEnabled(scalar)
        self.wl_reset_button.setEnabled(scalar)

        self._update_window_level_gesture_targets()

        self.wl_preset_combo.blockSignals(True)
        try:
            if not scalar or active is None:
                self.wl_preset_combo.setCurrentText("Default")
                return

            values = self.controller.window_level_for_cell(active)
            if values is None:
                self.wl_preset_combo.setCurrentText("Custom")
                return

            center, width = values
            preset_name = preset_name_for_window(center, width)
            if preset_name in VISIBLE_CT_PRESETS:
                self.wl_preset_combo.setCurrentText(preset_name)
            else:
                self.wl_preset_combo.setCurrentText("Custom")
        finally:
            self.wl_preset_combo.blockSignals(False)

    def _adjust_window_level(
        self,
        cell_id: int,
        delta_x: float,
        delta_y: float,
    ) -> None:
        self.controller.adjust_window_level(
            int(cell_id),
            float(delta_x),
            float(delta_y),
        )

    def _show_oblique(self):
        self.viewer_toolbar.close_panels()
        active = self.controller.active_cell_id()
        if active is None:
            return
        try:
            dialog = ObliqueWindow(self.controller, active, self)
            dialog.exec()
        except (ValueError, TypeError) as error:
            QMessageBox.warning(self, "Oblique MPR unavailable", str(error))
        finally:
            self._sync_orientation_controls()

    def _sync_orientation_controls(self) -> None:
        active = self.controller.active_cell_id()
        available = self.controller.available_orientations(active) if active is not None else ()
        self.orientation_buttons.blockSignals(True)
        try:
            self.orientation_buttons.setEnabled(bool(available))
            for index in range(self.orientation_buttons.count()):
                orientation = self.orientation_buttons.itemData(index)
                self.orientation_buttons.set_option_enabled(index, orientation in available)
            selected = self.navigation.state(active).orientation if active is not None else "axial"
            self.orientation_buttons.setCurrentIndex(self.orientation_buttons.findData(selected))
        finally:
            self.orientation_buttons.blockSignals(False)
        self.viewer_toolbar.oblique_button.setEnabled(len(available) >= 3)
        self.viewer_toolbar.oblique_button.setChecked(selected == "oblique")
        self.viewer_toolbar.oblique_button.setText("Edit oblique MPR…" if "oblique" in available else "Oblique MPR…")
        reason = ("Plan or edit oblique MPR in its separate three-view window" if len(available) >= 3 else
                  self.controller.mpr_unavailable_reason(active) if active is not None else "Select an image")
        self.viewer_toolbar.oblique_button.setToolTip(reason)
        self.orientation_buttons.setToolTip(reason)

    def _orientation_changed(self, index: int) -> None:
        active = self.controller.active_cell_id()
        if active is None or index < 0:
            return
        try:
            self.controller.set_orientation(active, self.orientation_buttons.itemData(index))
        except ValueError as error:
            QMessageBox.warning(self, "MPR unavailable", str(error))
        finally:
            self._sync_orientation_controls()

    def _window_level_preset_changed(self, text: str) -> None:
        active = self.controller.active_cell_id()
        if active is None:
            return

        name = str(text or "").strip()
        if name == "Custom":
            return

        try:
            if name == "Default":
                self.controller.reset_window_level(active)
            else:
                self.controller.apply_ct_window_preset(active, name)
        except (KeyError, ValueError) as error:
            QMessageBox.warning(self, "Window / Level", str(error))

    def _reset_window_level(self) -> None:
        active = self.controller.active_cell_id()
        if active is not None:
            self.controller.reset_window_level(active)

    def _show_viewport_status(self, cell_id: int) -> None:
        frame = self.controller.viewport_frame(cell_id)
        if frame is None:
            self.statusBar().showMessage(f"Active viewport: {cell_id + 1}")
            return

        wl_text = self._display_text(frame)
        if frame.slab is not None:
            wl_text += f" — {self._slab_text(frame)} — tools at centre plane"
        self.statusBar().showMessage(
            f"Viewport {cell_id + 1}: "
            f"{frame.modality or 'DICOM'} — "
            f"{frame.orientation_label} {frame.slice_index + 1}/{frame.slice_count}"
            f"{wl_text}"
        )

    def _on_viewer_event(self, event: ViewerEvent) -> None:
        if event.topic == 'presentation_changed':
            self.viewer_toolbar.close_panels()
            for viewport in self.viewports:
                viewport.clear_image()
                viewport.set_selected(viewport.cell_id == self.navigation.active_cell_id())
                self._refresh_viewport(viewport.cell_id)
            self._sync_viewport_controls()
            self._refresh_overlays()
            self.segment_presenter.refresh()
            self.measurement_presenter.refresh()
            self.statistics_palette.on_navigation(event)
            self.viewer_status.schedule_refresh()
            return
        if event.topic == 'derived_view_changed':
            self._refresh_viewport(event.cell_id)
            self._sync_viewport_controls()
            return
        if hasattr(self, "viewer_status"):
            self.viewer_status.schedule_refresh()
        if hasattr(self, "statistics_palette") and event.topic in (
            "workspace_imported",
            "workspace_restored", "datasets_changed",
            "project_loaded", "segments_changed", "coordinate_links_changed", "measurements_changed",
        ):
            self.statistics_palette.refresh("Inputs changed. Press Calculate for a current result.", reset_inputs=event.topic in ("workspace_restored", "project_loaded") or (event.topic=="workspace_imported" and bool((event.payload or {}).get("replaced"))))
        if hasattr(self, "statistics_palette") and event.topic in ("navigation_changed", "slab_changed", "crosshair_changed", "active_cell_changed", "visible_cells_changed", "series_assigned"):
            self.statistics_palette.on_navigation(event)
        if event.topic == "measurements_changed":
            self.measurement_presenter.refresh()
            return
        if event.topic == "three_d_changed":
            self.three_d_controls.refresh_options()
            return
        if event.topic == "segment_contours_changed":
            for cell_id in self.navigation.visible_cell_ids():
                self.viewports[cell_id].slice_scrollbar.setEnabled(self.controller.segment_tools.physical_draft() is None)
            self.segment_presenter.refresh()
            return
        if event.topic == "segment_preview":
            for cell_id in self.navigation.visible_cell_ids():
                self.viewports[cell_id].slice_scrollbar.setEnabled(self.controller.segment_tools.physical_draft() is None)
                self._refresh_viewport(cell_id)
            self.segment_presenter.refresh_effect_controls()
            return
        if event.topic in ("active_cell_changed", "visible_cells_changed", "workspace_imported", "workspace_restored", "datasets_changed", "series_assigned"):
            self.viewer_toolbar.close_panels()
        if event.topic == "project_loaded":
            warnings = self.workspace_presentations.restore_project(
                event.payload.get("workspace_state"), event.payload["presentation"],
                preserve_window=event.payload.get("preserve_window", False))
            self.statusBar().showMessage("Project restored — images, segmentations, relationships and views"
                                        + (". " + " ".join(warnings) if warnings else ""))
            return
        if event.topic == "preferences_changed":
            self.statistics_palette.preferences_changed()
            application_theme().apply(self.controller.user_preferences().theme)
            colors = self.controller.user_preferences().overlay_colors
            for viewport in self.viewports:
                viewport.set_overlay_colors(colors)
            self.measurement_presenter.refresh()
            self.segment_presenter.refresh()
            return
        if event.topic == "view_transform_changed":
            cell_id = event.cell_id
            adapter=self.controller.derived_views.get(cell_id)
            self.viewports[cell_id].set_view_transform(adapter.transform if adapter else self.navigation.view_transform(cell_id))
            self._sync_view_controls()
            self.segment_presenter.refresh()
            return
        if event.topic == "workspace_imported":
            if event.payload.get("replaced"):
                self.segment_presenter.disarm()
                self.measurement_presenter.restore_tool("none")
                self.view_controls.pan_button.setChecked(False)
                self.wl_tool_button.setChecked(False)
                self.crosshair_tool_button.setChecked(False)
                self.locator_checkbox.setChecked(False)
                self.workspace.reset_layout()
                self.layout_buttons.blockSignals(True)
                self.layout_buttons.setCurrentIndex(self.layout_buttons.findData(CollageLayout.GRID))
                self.layout_buttons.blockSignals(False)
                self.tool_palettes.reset()
                for viewport in self.viewports:
                    viewport.clear_image()
                    viewport.set_selected(viewport.cell_id == self.navigation.active_cell_id())
            if event.payload.get("replaced"):
                self.workspace_presentations.reset_for_case()
            self._refresh_series_list()
            for cell_id in self.navigation.visible_cell_ids():
                self._refresh_viewport(cell_id)
            self._sync_viewport_controls()
            self._refresh_overlays()
            self.statusBar().showMessage("Workspace replaced — ready to display new series" if event.payload.get("replaced")
                                        else "Import added — existing views retained")
            return
        if event.topic == "segments_changed":
            self._refresh_series_list()
            for cell_id in self.navigation.visible_cell_ids():
                self.viewports[cell_id].slice_scrollbar.setEnabled(self.controller.segment_tools.physical_draft() is None)
                self._refresh_viewport(cell_id)
            self._sync_viewport_controls()
            return
        if event.topic == "fusion_changed":
            self._refresh_series_list()
            for cell_id in range(self.navigation.cell_count):
                self._refresh_viewport(cell_id)
            self._sync_viewport_controls()
            self._refresh_overlays()
            return
        if event.topic == "slab_changed":
            self._refresh_viewport(event.cell_id)
            self._sync_slab_controls()
            self.measurement_presenter.refresh()
            self.segment_presenter.refresh()
            self._show_viewport_status(event.cell_id)
            return
        if event.topic in ("scroll_sync_changed", "coordinate_links_changed"):
            self._refresh_scroll_sync_controls()
            if event.topic == "coordinate_links_changed":
                for cell_id in self.navigation.visible_cell_ids():
                    self._refresh_viewport(cell_id)
                self._sync_viewport_controls()
                self._refresh_overlays()
            return
        if event.topic == "crosshair_changed":
            for cell_id in (event.payload or {}).get("changed_cells", ()):
                self._refresh_viewport(cell_id)
            self._sync_viewport_controls()
            self._refresh_overlays()
            if event.cell_id is not None:
                self._show_viewport_status(event.cell_id)
            skipped = (event.payload or {}).get("crosshair_skipped", ())
            if skipped:
                detail = "; ".join(f"View {cell_id + 1}: {reason}" for cell_id, reason in skipped)
                self.statusBar().showMessage(f"{self.statusBar().currentMessage()} | Crosshair skipped {detail}")
            return
        if event.topic in {"active_cell_changed", "visible_cells_changed"}:
            active = event.cell_id
            for viewport in self.viewports:
                viewport.set_selected(viewport.cell_id == active)
            self._sync_viewport_controls()
            self._refresh_overlays()
            if active is not None:
                self._show_viewport_status(active)
            return

        if event.topic == "datasets_changed" and (event.payload or {}).get("removed_series"):
            self._refresh_series_list()
            for cell in range(len(self.viewports)):
                self._refresh_viewport(cell)
            self._sync_viewport_controls()
            self._refresh_overlays()
            self.statusBar().showMessage("Series removed from workspace", 4000)
            return

        if event.topic == "datasets_changed":
            if (event.payload or {}).get("root_path") is not None:
                self.workspace_presentations.reset_for_case()
            for viewport in self.viewports:
                viewport.clear_image()
            self._refresh_series_list()
            self._sync_viewport_controls()
            self._refresh_overlays()
            payload = dict(event.payload or {})
            self.statusBar().showMessage(
                "Discovered {series_count} DICOM series "
                "({image_count} images; {ignored_files} files ignored)".format(
                    series_count=payload.get("series_count", 0),
                    image_count=payload.get("image_count", 0),
                    ignored_files=payload.get("ignored_files", 0),
                )
            )
            return

        if event.topic in {"series_assigned", "navigation_changed", "display_changed"}:
            if event.cell_id is None:
                return
            changed = dict.fromkeys((event.cell_id, *(event.payload or {}).get("changed_cells", ())))
            for cell_id in changed:
                self._refresh_viewport(cell_id)
            self._sync_viewport_controls()
            self._refresh_overlays()
            self._show_viewport_status(event.cell_id)
            skipped = (event.payload or {}).get("sync_skipped", ())
            if skipped:
                detail = "; ".join(f"View {cell_id + 1}: {reason}" for cell_id, reason in skipped)
                self.statusBar().showMessage(f"{self.statusBar().currentMessage()} | Sync skipped {detail}")
