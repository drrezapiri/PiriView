"""Separate editable MPR planner; draft navigation is owned by ObliqueWorkspace."""
from dataclasses import replace
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout,
    QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from piriview.app.oblique import ObliqueWorkspace
from piriview.rendering.annotations import edge_labels
from piriview.ui.frame_display import frame_pixels
from piriview.ui.fusion_window import number_box
from piriview.ui.icons import set_button_icon
from piriview.ui.oblique_viewport import ObliqueViewport
from piriview.ui.pet_controls import PetControls
from piriview.ui.slab_controls import SlabControls


class ObliqueWindow(QDialog):
    def __init__(self, controller, cell_id, parent=None):
        super().__init__(parent)
        self.workspace = ObliqueWorkspace(controller, cell_id)
        self.setWindowTitle('Oblique MPR — plan and apply to a cell')
        self.resize(1260, 800)
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(60)
        self._refresh_timer.timeout.connect(self._refresh)
        root = QVBoxLayout(self)
        help_label = QLabel('Click or drag the centre to move the shared point. Drag a coloured reference line away from the centre to rotate. '
                            'Wheel browses parallel planes; Ctrl+wheel zooms; right/middle drag pans.')
        help_label.setWordWrap(True)
        root.addWidget(help_label)
        middle = QHBoxLayout()
        self.views = []
        for i in range(3):
            view = ObliqueViewport(i)
            view.activated.connect(self._select)
            view.slice_step.connect(lambda i, delta: self._run(self.workspace.step, i, delta))
            view.crosshair_requested.connect(lambda i, row, col: self._run(self.workspace.pick, i, row, col))
            view.rotation_requested.connect(lambda i, a, b: self._run(self.workspace.drag_angle, i, a, b))
            view.view_requested.connect(lambda *args: self._run(self.workspace.controller.change_view, *args))
            view.curtain_toggled.connect(self._curtain_toggle)
            view.curtain_requested.connect(self._curtain_position)
            self.views.append(view)
            middle.addWidget(view, 1)
        panel = QWidget()
        controls = QVBoxLayout(panel)
        controls.addWidget(QLabel('Plane orientation'))
        form = QFormLayout()
        self.angles = [number_box(-180, 180, step=.5) for _ in range(3)]
        for name, box in zip(('Patient X, °', 'Patient Y, °', 'Patient Z, °'), self.angles):
            form.addRow(name, box)
            box.valueChanged.connect(self._angles_changed)
        self.step_box = number_box(.01, 1000, self.workspace.navigation.state(0).oblique.step_mm, step=.1)
        self.step_box.setSuffix(' mm')
        self.step_box.valueChanged.connect(lambda value: self._run(self.workspace.set_step, value))
        form.addRow('Scroll step', self.step_box)
        controls.addLayout(form)
        reset = QPushButton('Reset orientation')
        set_button_icon(reset, 'reset')
        reset.clicked.connect(lambda: self._run(self.workspace.set_angles, (0, 0, 0)))
        controls.addWidget(reset)
        explanation = QLabel('Angles rotate the source triad about patient X, then Y, then Z around the shared point. '
                              'Preview resolution is reduced during planning; Apply uses the full plane grid.')
        explanation.setWordWrap(True)
        controls.addWidget(explanation)
        controls.addWidget(QLabel('Selected preview display'))
        display = QFormLayout()
        self.center, self.width = number_box(-1e9, 1e9), number_box(.01, 2e9, 400)
        display.addRow('Level', self.center)
        display.addRow('Width', self.width)
        controls.addLayout(display)
        self.center.valueChanged.connect(self._window_changed)
        self.width.valueChanged.connect(self._window_changed)
        self.pet_controls = PetControls()
        self.pet_controls.range_changed.connect(lambda *args: self._run(self.workspace.controller.set_pet_display_range, *args))
        self.pet_controls.colormap_changed.connect(lambda *args: self._run(self.workspace.controller.set_pet_colormap, *args))
        self.pet_controls.reset_requested.connect(lambda *args: self._run(self.workspace.controller.reset_pet_display_range, *args))
        controls.addWidget(self.pet_controls)
        self.slab_controls = SlabControls()
        self.slab_controls.changed.connect(lambda *args: self._run(self.workspace.controller.set_slab, *args))
        controls.addWidget(self.slab_controls)
        controls.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(panel)
        scroll.setMinimumWidth(275)
        scroll.setMaximumWidth(300)
        middle.addWidget(scroll)
        root.addLayout(middle, 1)
        destination = QHBoxLayout()
        destination.addWidget(QLabel('Apply selected preview to'))
        self.target_combo = QComboBox()
        for i in controller.navigation.visible_cell_ids():
            context = controller.navigation.context(i)
            description = controller.imaging.series_by_id(context['dataset_id']).description if context else 'Empty'
            self.target_combo.addItem(f'View {i+1} · {description}', i)
        self.target_combo.setCurrentIndex(self.target_combo.findData(cell_id))
        destination.addWidget(self.target_combo, 1)
        self.link_rotation = QCheckBox('Also apply orientation to visible synced views')
        self.link_rotation.setToolTip('Requires Sync membership and a valid coordinate relationship for every peer. Existing per-cell display settings are preserved.')
        destination.addWidget(self.link_rotation)
        root.addLayout(destination)
        self.status = QLabel('Draft only. Apply stores an editable view of the original volume.')
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        root.addWidget(self.status)
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton('Cancel')
        set_button_icon(cancel, 'close')
        cancel.clicked.connect(self.reject)
        self.apply_button = QPushButton('Apply to cell')
        set_button_icon(self.apply_button, 'check')
        self.apply_button.clicked.connect(self._apply)
        buttons.addWidget(cancel)
        buttons.addWidget(self.apply_button)
        root.addLayout(buttons)
        self._refresh()

    def _run(self, function, *args):
        try:
            function(*args)
            self.status.setText('Draft only. Apply stores an editable view of the original volume.')
            if not self._refresh_timer.isActive():
                self._refresh_timer.start()
        except (ValueError, TypeError, IndexError) as error:
            self.status.setText(str(error))

    def _select(self, cell_id):
        self.workspace.navigation.select_cell(cell_id)
        self._refresh_controls()
        for view in self.views:
            view.set_selected(view.cell_id == cell_id)

    def _angles_changed(self, _value):
        self._run(self.workspace.set_angles, tuple(box.value() for box in self.angles))

    def _window_changed(self, _value):
        self._run(self.workspace.controller.set_window_level, self.workspace.navigation.active_cell_id(), self.center.value(), self.width.value())

    def _curtain_toggle(self, cell_id, dataset_id, enabled):
        state = self.workspace.navigation.state(cell_id)
        self._run(self.workspace.controller.set_fusion_display, cell_id, replace(state.fusion, curtain_enabled=enabled))

    def _curtain_position(self, cell_id, dataset_id, position):
        state = self.workspace.navigation.state(cell_id)
        self._run(self.workspace.controller.set_fusion_display, cell_id, replace(state.fusion, curtain_position=position))

    def _refresh_controls(self):
        nav = self.workspace.navigation
        cell_id = nav.active_cell_id()
        state = nav.state(cell_id)
        frame = self.workspace.frame(cell_id)
        for box, value in zip(self.angles + [self.center, self.width, self.step_box],
                              [*self.workspace.angles(), frame.window_center or 0, frame.window_width or 1, state.oblique.step_mm]):
            box.blockSignals(True)
            box.setValue(value)
            box.blockSignals(False)
        scalar = frame.pet_display is None or frame.fusion_display is not None
        self.center.setEnabled(scalar)
        self.width.setEnabled(scalar)
        self.pet_controls.setVisible(frame.pet_display is not None)
        self.pet_controls.set_state(cell_id, frame.pet_display, frame.pet_units)
        self.slab_controls.set_state(cell_id, state.slab, self.workspace.controller.slab_available(cell_id))

    def _refresh(self):
        for view in self.views:
            cell_id = view.cell_id
            frame = self.workspace.frame(cell_id)
            pixels = frame_pixels(frame)
            setter = view.set_rgb_image if pixels.ndim == 3 else view.set_grayscale_image
            setter(pixels, pixel_spacing=frame.pixel_spacing)
            view.set_corner_details(frame.description, f'Plane {cell_id+1}\nOblique {frame.slice_index+1}/{frame.slice_count}',
                                    f'WL {frame.window_center:g} / WW {frame.window_width:g}', edge_labels(frame.geometry), geometry=frame.geometry)
            view.set_slab_text(f"{frame.slab.settings.mode.value} {frame.slab.settings.thickness_mm:g} mm" if frame.slab else "",
                               "Linked tools use the centre plane; labels are sampled on that plane.")
            view.set_view_transform(self.workspace.navigation.view_transform(cell_id), (frame.dataset_id, frame.orientation))
            view.set_fusion_state(frame.dataset_id, frame.orientation, frame.fusion_display)
            view.set_overlay_colors(self.workspace.main.user_preferences().overlay_colors)
            view.image_label.planning_lines = self.workspace.lines(cell_id)
            view.image_label.planning_point = self.workspace.point_pixel(cell_id)
            view.image_label.update()
            view.set_selected(cell_id == self.workspace.navigation.active_cell_id())
            view.title_label.setText(f'Plane {cell_id+1}')
        self._refresh_controls()

    def _apply(self):
        try:
            self.workspace.commit(self.workspace.navigation.active_cell_id(), self.target_combo.currentData(),
                                  rotate_linked=self.link_rotation.isChecked())
        except (ValueError, TypeError) as error:
            self.status.setText(str(error))
            return
        self._refresh_timer.stop()
        self.accept()

    def done(self, result):
        self._refresh_timer.stop()
        super().done(result)
