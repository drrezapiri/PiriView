"""Thin 3D palette; patient data is rendered in an isolated child process."""
from weakref import ref

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QComboBox, QFormLayout, QHBoxLayout, QLabel, QSizePolicy,
    QMessageBox, QPushButton, QVBoxLayout, QWidget)

from piriview.three_d.process import RendererProcess
from piriview.ui.icons import set_button_icon


class ThreeDControls(QWidget):
    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.process = RendererProcess(self._write_package)
        self._source_stamp = None
        self._scene_mask = None
        self._refreshing = False
        self._last_child_state = None
        layout = QVBoxLayout(self)
        heading = QLabel("3D render"); heading.setWordWrap(True); layout.addWidget(heading)
        description = QLabel("Adjust CT, fused images, cut planes and surfaces inside the 3D window.")
        description.setWordWrap(True); layout.addWidget(description)

        form = QFormLayout(); form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows); layout.addLayout(form)
        self.segmentation_combo = QComboBox(); self.segmentation_combo.setAccessibleName("3D segmentation")
        self.segmentation_combo.currentIndexChanged.connect(self._segmentation_changed)
        form.addRow("Source", self.segmentation_combo)
        self.segmentation_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.segmentation_combo.setMinimumContentsLength(8)
        self.segmentation_combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.open_button = QPushButton("Open selected in 3D"); set_button_icon(self.open_button, "3d")
        self.open_button.setAccessibleName("Open selected segmentation in 3D")
        self.open_button.clicked.connect(self._open); layout.addWidget(self.open_button)
        self.open_button.setToolTip("Open the selected segmentation and adjust its rendering in the detached window")

        self.notice = QLabel(); self.notice.setWordWrap(True); layout.addWidget(self.notice)
        row = QHBoxLayout(); layout.addLayout(row)
        self.test_button = QPushButton("Open test scene")
        set_button_icon(self.test_button, "3d")
        self.test_button.setToolTip("Open synthetic data to diagnose 3D graphics")
        self.test_button.clicked.connect(self._open_test); row.addWidget(self.test_button)
        self.close_button = QPushButton("Close 3D"); set_button_icon(self.close_button, "clear")
        self.close_button.setToolTip("Close the detached 3D window")
        self.close_button.clicked.connect(self.shutdown); row.addWidget(self.close_button)
        self.status_label = QLabel(); self.status_label.setWordWrap(True); layout.addWidget(self.status_label)
        layout.addStretch(1)
        self.timer = QTimer(self); self.timer.setInterval(250); self.timer.timeout.connect(self.refresh)
        self.refresh_options(); self.refresh()

    def refresh_options(self):
        self._refreshing = True
        try:
            state = self.controller.three_d_state()
            options = self.controller.three_d_options()
            self.segmentation_combo.clear()
            for identity, name, _, _ in options:
                self.segmentation_combo.addItem(name, identity)
            identity = state.segmentation_id or state.fusion_id
            self.segmentation_combo.setCurrentIndex(self.segmentation_combo.findData(identity))
            selected = next((x for x in options if x[0] == identity), None)
            has_mask = selected is not None
            has_image = selected is not None and bool(selected[3])
            self.notice.setText("Load a segmentation or create a reviewed fused image." if not has_mask else
                "No reviewed scalar-image association is available; colored label planes remain available." if not has_image else
                "Rendering adjustments are in the 3D window.")
            idle = not self.process.poll().running
            self.open_button.setEnabled(has_mask and idle)
            self.segmentation_combo.setEnabled(idle)
        finally:
            self._refreshing = False

    def _segmentation_changed(self):
        if self._refreshing or self.segmentation_combo.currentData() is None:
            return
        try:
            self.controller.select_three_d_segmentation(self.segmentation_combo.currentData())
        except ValueError as error:
            QMessageBox.warning(self, "3D unavailable", str(error))
        self.refresh_options()

    def _stamp(self):
        c = self.controller
        return c.imaging.catalog_revision, c.imaging.alignment_revision, c.segmentation.revision

    def _write_package(self, output, scene):
        from piriview.three_d.package import write_scene
        from piriview.ui.background import run_batch_task
        run_batch_task(self, 'Preparing immutable 3D snapshot…',
            lambda cancel, progress: write_scene(output, scene, cancel=cancel, progress=progress),
            with_progress=True, title='Open in 3D')
        if self._stamp() != self._source_stamp:
            raise ValueError('The source changed while preparing the 3D snapshot. Reopen the scene.')

    def _open(self):
        try:
            scene = self.controller.three_d_scene()
        except ValueError as error:
            QMessageBox.warning(self, "3D unavailable", str(error)); return
        self._source_stamp = self._stamp()
        self._scene_mask = (scene.state.segmentation_id, ref(scene.mask_values)) if scene.state.segmentation_id else None
        self.process.start(scene); self._last_child_state = None; self.timer.start(); self.refresh()

    def _open_test(self):
        self._scene_mask = None
        self._source_stamp = None
        self.process.start(); self._last_child_state = None; self.timer.start(); self.refresh()

    def refresh(self):
        status = self.process.poll()
        message = status.message
        if status.running and self._scene_mask is not None:
            identity, pixels = self._scene_mask
            try:
                current = self.controller.segmentation.get(identity).values
            except KeyError:
                current = None
            if current is None or current is not pixels():
                self.process.stop()
                status = self.process.poll()
                self._scene_mask = None
                message = "Segmentation changed. Open the updated segmentation in 3D."
        self.status_label.setText(message)
        if status.state is not None and status.state != self._last_child_state and self._source_stamp == self._stamp():
            try:
                self.controller.apply_three_d_child_state(status.state)
                self._last_child_state = status.state
            except ValueError:
                pass
        self.close_button.setEnabled(status.running)
        self.test_button.setEnabled(not status.running)
        if not status.running:
            self.timer.stop()
        self.refresh_options()

    def shutdown(self):
        self.timer.stop(); self.process.stop(); self.refresh()
