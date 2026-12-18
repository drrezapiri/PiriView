"""Separate fusion setup window; all sampling/navigation lives behind a workspace."""

from dataclasses import replace
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from piriview.core.display import PetDisplay
from piriview.fusion.models import FusionSeriesDescriptor
from piriview.fusion.workspace import FusionWorkspace
from piriview.rendering.fusion import render_fusion
from piriview.ui.fusion_controls import FusionControls
from piriview.ui.pet_controls import PetControls
from piriview.ui.viewport import ViewportWidget


def number_box(low, high, value=0, decimals=2, step=1):
    box = QDoubleSpinBox()
    box.setRange(low, high)
    box.setDecimals(decimals)
    box.setSingleStep(step)
    box.setValue(value)
    box.setKeyboardTracking(False)
    return box


class FusionWindow(QDialog):
    def __init__(self, controller, parent=None, *, existing_id=None, background_id=None, overlay_id=None):
        super().__init__(parent)
        self.controller = controller
        self.workspace = FusionWorkspace(controller.imaging)
        self.existing_id = existing_id
        self.result_descriptor = None
        self.setWindowTitle("Edit fused-image alignment" if existing_id else "Create fused image")
        self.resize(1180, 780)
        self._ready = False
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(100)
        self._refresh_timer.timeout.connect(self._refresh)

        root = QVBoxLayout(self)
        sources = QFormLayout()
        self.ct_combo, self.pet_combo = QComboBox(), QComboBox()
        for combo in (self.ct_combo, self.pet_combo):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(20)
        for item in controller.series_catalog():
            if isinstance(item, FusionSeriesDescriptor):
                continue
            modality = item.modality.strip().upper()
            title = f"{item.series_number or ''} · {item.description or item.modality}"
            if modality == "CT":
                self.ct_combo.addItem(title, item.dataset_id)
            if modality not in ("FUSION", "SEG", "RTSTRUCT", "RGB"):
                self.pet_combo.addItem(title, item.dataset_id)
        sources.addRow("CT reference", self.ct_combo)
        sources.addRow("Fused overlay", self.pet_combo)
        if self.pet_combo.currentData() == self.ct_combo.currentData():
            replacement = next((index for index in range(self.pet_combo.count())
                                if self.pet_combo.itemData(index) != self.ct_combo.currentData()), -1)
            self.pet_combo.setCurrentIndex(replacement)
        self.name_edit = QLineEdit("Fused image")
        sources.addRow("Series name", self.name_edit)
        root.addLayout(sources)

        middle = QHBoxLayout()
        self.views = []
        for cell_id in range(3):
            view = ViewportWidget(cell_id)
            view.title_label.setText(("Axial", "Coronal", "Sagittal")[cell_id])
            view.slice_step.connect(self._step)
            view.view_requested.connect(self._change_view)
            view.curtain_requested.connect(self._curtain_position)
            view.curtain_toggled.connect(self._curtain_toggle)
            self.views.append(view)
            middle.addWidget(view, 1)

        panel = QWidget()
        controls = QVBoxLayout(panel)
        controls.addWidget(QLabel("Preview display"))
        form = QFormLayout()
        self.center = number_box(-100000, 100000, 40)
        self.width = number_box(.01, 200000, 400)
        form.addRow("CT level", self.center)
        form.addRow("CT width", self.width)
        controls.addLayout(form)
        self.center.valueChanged.connect(self._display_changed)
        self.width.valueChanged.connect(self._display_changed)
        self.pet_controls = PetControls(title="Overlay display",
            empty_text="Select a scalar overlay.", target_name="overlay")
        self.pet_controls.range_changed.connect(self._pet_range)
        self.pet_controls.colormap_changed.connect(self._pet_colormap)
        self.pet_controls.reset_requested.connect(self._pet_reset)
        controls.addWidget(self.pet_controls)
        self.fusion_controls = FusionControls()
        self.fusion_controls.changed.connect(self._fusion_display)
        controls.addWidget(self.fusion_controls)

        self.manual_box = QCheckBox("Show manual alignment controls")
        controls.addWidget(self.manual_box)
        self.manual_panel = QWidget()
        manual = QFormLayout(self.manual_panel)
        manual.setContentsMargins(0, 0, 0, 0)
        self.translations = [number_box(-5000, 5000, step=.5) for _ in range(3)]
        self.rotations = [number_box(-180, 180, step=.5) for _ in range(3)]
        for label, box in zip(("X · left (+), mm", "Y · posterior (+), mm", "Z · head (+), mm", "Rotate X, °", "Rotate Y, °", "Rotate Z, °"), self.translations + self.rotations):
            manual.addRow(label, box)
            box.valueChanged.connect(self._alignment_changed)
        self.manual_panel.setVisible(False)
        self.manual_box.toggled.connect(self.manual_panel.setVisible)
        controls.addWidget(self.manual_panel)
        self.reset_alignment_button = QPushButton("Reset to original coordinates")
        self.reset_alignment_button.clicked.connect(self._reset_alignment)
        controls.addWidget(self.reset_alignment_button)
        explanation = QLabel("CT stays fixed. The overlay moves in patient coordinates. Rotations are around the CT volume centre. Changes apply to this exact pair in every fused and linked view when you commit.")
        explanation.setWordWrap(True)
        controls.addWidget(explanation)
        controls.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(panel)
        scroll.setMinimumWidth(280)
        scroll.setMaximumWidth(320)
        middle.addWidget(scroll)
        root.addLayout(middle, 1)
        self.status = QLabel("Choose a CT reference and scalar overlay. Scroll each preview to inspect alignment.")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        root.addWidget(self.status)
        self.confirm = QCheckBox("I have reviewed and accept this fused-image alignment")
        root.addWidget(self.confirm)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.commit_button = QPushButton("Apply pair alignment" if existing_id else "Add fused series")
        self.commit_button.setEnabled(False)
        self.commit_button.clicked.connect(self._commit)
        self.confirm.toggled.connect(lambda value: self.commit_button.setEnabled(value and self._ready))
        buttons.addWidget(self.commit_button)
        root.addLayout(buttons)
        seed = controller.imaging.fusion_descriptor(existing_id) if existing_id else None
        if not seed and (background_id is not None or overlay_id is not None):
            # Select before connecting signals: one ordinary preview initialization.
            self.ct_combo.setCurrentIndex(self.ct_combo.findData(background_id))
            self.pet_combo.setCurrentIndex(self.pet_combo.findData(overlay_id))
        if seed:
            self.ct_combo.setCurrentIndex(self.ct_combo.findData(seed.base_dataset_id))
            self.pet_combo.setCurrentIndex(self.pet_combo.findData(seed.overlay_dataset_id))
            self.name_edit.setText(seed.description)
            for widget in (self.ct_combo, self.pet_combo, self.name_edit):
                widget.setEnabled(False)
        self.ct_combo.currentIndexChanged.connect(self._sources_changed)
        self.pet_combo.currentIndexChanged.connect(self._sources_changed)
        self._sources_changed()

    def _sources_changed(self):
        self._ready = False
        self.confirm.setChecked(False)
        self.commit_button.setEnabled(False)
        for view in self.views:
            view.clear_image()
        try:
            seed = self.controller.imaging.fusion_descriptor(self.existing_id) if self.existing_id else None
            self.workspace.select_sources(self.ct_combo.currentData() or "", self.pet_combo.currentData() or "", seed)
            self._zero_adjustments()
            self._ready = True
            self._sync_controls()
            self._refresh()
        except (ValueError, KeyError, OSError) as error:
            self.status.setText(str(error))

    def _zero_adjustments(self):
        for box in self.translations + self.rotations:
            box.blockSignals(True)
            box.setValue(0)
            box.blockSignals(False)

    def _sync_controls(self):
        frame = self.workspace.preview(0)
        for box, value in ((self.center, frame.center), (self.width, frame.width)):
            box.blockSignals(True)
            box.setValue(value)
            box.blockSignals(False)
        self.pet_controls.set_state(0, frame.pet, frame.units)
        self.pet_controls.colormap_combo.setEnabled(frame.display.overlay_mode == "pet")
        self.fusion_controls.set_state(0, frame.display)

    def _refresh(self):
        if not self._ready:
            return
        try:
            for cell_id, view in enumerate(self.views):
                frame = self.workspace.preview(cell_id)
                rendered = render_fusion(frame.plane.pixels, frame.overlay, center=frame.center, width=frame.width,
                    pet=frame.pet, display=frame.display, invert_base=frame.invert_base, invert_overlay=frame.invert_overlay)
                view.set_rgb_image(rendered, f"{frame.plane.slice_index + 1}/{frame.plane.slice_count}", pixel_spacing=frame.plane.pixel_spacing)
                view.set_view_transform(self.workspace.navigation.view_transform(cell_id), (self.workspace.base_id, frame.plane.orientation))
                view.set_fusion_state(self.workspace.base_id, frame.plane.orientation, frame.display)
                view.set_slab_text("" if frame.has_coverage else "No overlay coverage on this plane", "")
            self.status.setText("Preview only · scroll each plane to inspect. " +
                (self.workspace.alignment_hint if self.workspace.mapping.is_identity else "User-defined rigid alignment · adjustments are relative to the alignment at opening."))
        except (ValueError, KeyError) as error:
            self.status.setText(str(error))
            self.commit_button.setEnabled(False)

    def _change_view(self, cell_id, action, x, y, steps):
        if self._ready:
            self.workspace.navigation.change_view(cell_id, action, x, y, steps)
            state = self.workspace.navigation.state(cell_id)
            self.views[cell_id].set_view_transform(self.workspace.navigation.view_transform(cell_id),
                (self.workspace.base_id, state.orientation))

    def _step(self, cell_id, delta):
        if self._ready:
            self.workspace.step(cell_id, delta)
            self._refresh()

    def _display_changed(self):
        if self._ready:
            frame = self.workspace.preview(0)
            self.workspace.set_display(self.center.value(), self.width.value(), frame.pet, frame.display)
            self._refresh_timer.start()

    def _pet_range(self, cell_id, low, high):
        frame = self.workspace.preview(0)
        self.workspace.set_display(frame.center, frame.width, replace(frame.pet, minimum=low, maximum=high), frame.display)
        self._sync_controls()
        self._refresh_timer.start()

    def _pet_colormap(self, cell_id, colormap):
        frame = self.workspace.preview(0)
        self.workspace.set_display(frame.center, frame.width, replace(frame.pet, colormap=colormap), frame.display)
        self._sync_controls()
        self._refresh_timer.start()

    def _pet_reset(self, cell_id):
        self.workspace.reset_pet_range()
        self._sync_controls()
        self._refresh_timer.start()

    def _fusion_display(self, cell_id, display):
        frame = self.workspace.preview(0)
        self.workspace.set_display(frame.center, frame.width, frame.pet, display)
        self._sync_controls()
        self._refresh_timer.start()

    def _curtain_position(self, cell_id, dataset_id, position):
        frame = self.workspace.preview(cell_id)
        self.workspace.navigation.set_fusion_display(cell_id, replace(frame.display, curtain_position=position))
        self._sync_controls()
        self._refresh()

    def _curtain_toggle(self, cell_id, dataset_id, enabled):
        frame = self.workspace.preview(cell_id)
        self.workspace.navigation.set_fusion_display(cell_id, replace(frame.display, curtain_enabled=enabled))
        self._sync_controls()
        self._refresh()

    def _alignment_changed(self):
        if self._ready:
            self.workspace.adjust_alignment(tuple(b.value() for b in self.translations), tuple(b.value() for b in self.rotations))
            self.confirm.setChecked(False)
            self._refresh_timer.start()

    def _reset_alignment(self):
        if self._ready:
            self.workspace.reset_alignment()
            self._zero_adjustments()
            self.confirm.setChecked(False)
            self._refresh()

    def _commit(self):
        try:
            self.result_descriptor = self.workspace.commit(description=self.name_edit.text(), confirmed=self.confirm.isChecked(), existing_id=self.existing_id)
        except (ValueError, KeyError) as error:
            self.status.setText(str(error))
            return
        self.controller.fusion_changed()
        self.accept()
