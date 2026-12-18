"""Essential view presentation transitions; NavigationService owns suspended views."""
from PySide6.QtCore import QSignalBlocker
from piriview.core.workspace import CollageLayout, WorkspacePresentation
from piriview.project.workspaces import WorkspaceState, WorkspaceView, WORKSPACE_DOMAINS, view_presentation


class WorkspacePresentations:
    def __init__(self, window):
        self.window = window
        self.lung = False
        self.layouts = {}
        self.generation = window.navigation.presentation_generation
        self.restoring = False

    def validate_transition(self, previous, target):
        if not self.restoring and previous != target and 'lung' in (previous, target):
            self.window.controller.require_presentation_transition()

    def _restore_layout(self, state):
        window = self.window
        window.workspace.restore_presentation(state)
        with QSignalBlocker(window.layout_buttons):
            window.layout_buttons.setCurrentIndex(window.layout_buttons.findData(window.workspace.mode))
        window.restore_view_tools(state)

    def set_lung(self, active):
        if self.restoring:
            return
        window = self.window
        if self.generation != window.navigation.presentation_generation:
            self.layouts.clear()
            self.lung = False
            self.generation = window.navigation.presentation_generation
        if self.lung == active:
            return
        window.controller.require_presentation_transition()
        previous = 'lung' if self.lung else 'viewer'
        target = 'lung' if active else 'viewer'
        self.layouts[previous] = view_presentation(window.project_presentation())
        state = self.layouts.get(target, WorkspacePresentation())
        window.navigation.switch_presentation(target)
        self.lung = active
        self._restore_layout(state)
        window.controller.notify_presentation_changed()

    def capture(self):
        """Copy UI metadata alongside snapshots supplied by the navigation owner."""
        window = self.window
        active = window.workspace_manager.active_id
        domain = WORKSPACE_DOMAINS[active]
        if self.restoring or window.navigation.presentation_id != domain:
            raise ValueError('Workspace presentation is changing; save again when ready.')
        return WorkspaceState(active, {
            key: WorkspaceView(snapshot, view_presentation(self.layouts.get(key, WorkspacePresentation())))
            for key, snapshot in window.navigation.presentation_snapshots().items() if key != domain})

    def restore_project(self, state, presentation, *, preserve_window=False):
        """One guarded lifecycle after staged owners have been committed."""
        window = self.window
        state = state or WorkspaceState()
        self.restoring = True
        try:
            self.layouts = {key: view.presentation for key, view in state.inactive.items()}
            self.generation = window.navigation.presentation_generation
            self.lung = window.navigation.presentation_id == 'lung'
            self._restore_layout(presentation)
            warnings = list(state.warnings)
            if not window.workspace_manager.switch(state.active_workspace, refresh=True):
                if self.lung:
                    self.layouts['lung'] = view_presentation(presentation)
                window.navigation.switch_presentation('viewer')
                self.lung = False
                presentation = self.layouts.pop('viewer', WorkspacePresentation())
                window.workspace_manager.switch('standard', refresh=True)
                warnings.append('Saved workspace could not activate; Standard Viewer restored.')
            window._restore_project_presentation(presentation, preserve_window=preserve_window)
            return tuple(warnings)
        finally:
            self.restoring = False

    def reset_for_case(self):
        """New case/project invalidates inactive layouts and navigation together."""
        if self.restoring:
            return
        active = self.window.workspace_manager.active_id == 'lung'
        self.layouts.clear()
        self.lung = False
        self.generation = self.window.navigation.presentation_generation
        if active:
            self.set_lung(True)

    def load_fusion(self, identity):
        window = self.window
        if not self.lung:
            raise ValueError('Open Lung Perfusion before loading volumes.')
        window.controller.load_fusion_triplet(identity)
        self._restore_layout(WorkspacePresentation(layout=CollageLayout.ONE_PLUS_TWO.value))
        window.controller.notify_presentation_changed()

    def current_fusion(self):
        """Resolve the loaded triplet from Nav2, never from selection or a mirror."""
        if not self.lung:
            return None
        window = self.window
        ids = tuple((window.navigation.context(i) or {}).get('dataset_id') for i in range(3))
        descriptor = window.imaging.fusion_descriptor(ids[0])
        if descriptor is None or ids[1:] != (descriptor.base_dataset_id, descriptor.overlay_dataset_id):
            return None
        return descriptor.dataset_id

    def mask_volumes(self):
        from piriview.ui.mask_volume import show_mask_volume
        window = self.window
        target = self.current_fusion()
        if target is None:
            raise ValueError('Load Fusion volumes before masking.')
        window.controller.require_presentation_transition()
        generation = window.navigation.presentation_generation
        expected = window.navigation.workspace_snapshot()

        def created(identity):
            nonlocal expected
            if (not self.lung or generation != window.navigation.presentation_generation
                    or window.navigation.workspace_snapshot() != expected):
                raise ValueError('Workspace views changed while masking. Load the new result explicitly.')
            window.controller.load_fusion_triplet(identity, preserve_presentation=True)
            window.controller.notify_presentation_changed()
            expected = window.navigation.workspace_snapshot()

        show_mask_volume(window, target=target, on_created=created)
