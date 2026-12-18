"""Compact post-processing intentions; calculation and masks stay in services."""
from PySide6.QtWidgets import QWidget, QVBoxLayout, QFormLayout, QComboBox, QDoubleSpinBox, QPushButton, QLabel, QSizePolicy
from piriview.segmentation.postprocessing import OPERATIONS, calculate_postprocess
from piriview.ui.background import run_effect_task
from piriview.ui.icons import set_button_icon


class PostprocessControls(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.form = QFormLayout()
        self.operation = QComboBox()
        for value, title in OPERATIONS.items():
            compact = {"smooth": "Gaussian smooth", "keep_largest": "Keep largest", "remove_small": "Remove small"}
            self.operation.addItem(compact.get(value, title), value)
        self.operation.setAccessibleName("Post-processing tool")
        self.form.addRow("Tool", self.operation)
        self.scope = QComboBox()
        for title, value in (("Current slice", "slice"), ("Every slice (2D)", "slices"),
                             ("True 3D", "volume"), ("All 3 planes", "all_planes")):
            self.scope.addItem(title, value)
        self.scope.setAccessibleName("Post-processing extent")
        self.scope.setToolTip("Native mask slices. All 3 planes fills holes sequentially: axial → coronal → sagittal; this differs from true 3D cavities.")
        self.form.addRow("Extent", self.scope)
        self.orientation = QComboBox()
        for name in ("axial", "coronal", "sagittal"):
            self.orientation.addItem(name.title(), name)
        self.orientation.setAccessibleName("Post-processing native orientation")
        self.form.addRow("Plane", self.orientation)
        self.radius = QDoubleSpinBox()
        self.radius.setRange(.01, 100)
        self.radius.setDecimals(2)
        self.radius.setValue(1)
        self.radius.setSuffix(" mm")
        self.radius.setKeyboardTracking(False)
        self.radius.setAccessibleName("Physical morphology radius or Gaussian sigma")
        self.radius.setToolTip("Physical radius at voxel centres; smoothing uses Gaussian sigma and rethresholds at 0.5. Opening erodes then dilates; Closing dilates then erodes.")
        self.form.addRow("Radius", self.radius)
        self.limit = QDoubleSpinBox()
        self.limit.setRange(0, 1000000000)
        self.limit.setDecimals(2)
        self.limit.setKeyboardTracking(False)
        self.limit.setAccessibleName("Physical hole or island size limit")
        self.form.addRow("Max. hole", self.limit)
        for field in (self.operation, self.scope, self.orientation, self.radius, self.limit):
            field.setMinimumWidth(72)
            field.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        layout.addLayout(self.form)
        self.apply = QPushButton("Apply")
        set_button_icon(self.apply, "check")
        self.apply.setAccessibleName("Apply segment post-processing")
        self.apply.setToolTip("Change only the selected segment, preserve other labels and locked regions, and create one Undo action. Manual contour keys are retained.")
        layout.addWidget(self.apply)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.operation.currentIndexChanged.connect(self.refresh)
        self.scope.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def refresh(self):
        op = self.operation.currentData()
        all_planes = self.scope.findData("all_planes")
        self.scope.model().item(all_planes).setEnabled(op == "fill_holes")
        if op != "fill_holes" and self.scope.currentData() == "all_planes":
            self.scope.setCurrentIndex(self.scope.findData("volume"))
        scope = self.scope.currentData()
        self.form.setRowVisible(self.orientation, scope == "slices")
        self.form.setRowVisible(self.radius, op in ("erode", "dilate", "open", "close", "smooth"))
        self.form.labelForField(self.radius).setText("Sigma" if op == "smooth" else "Radius")
        self.form.setRowVisible(self.limit, op in ("fill_holes", "remove_small"))
        self.form.labelForField(self.limit).setText("Min. island" if op == "remove_small" else "Max. hole")
        self.limit.setSuffix(" mm³" if scope == "volume" else " mm²")
        self.limit.setSpecialValueText("" if op == "remove_small" else "All holes")
        self.limit.setToolTip("Remove islands smaller than this size; equal sizes are retained." if op == "remove_small"
                              else "Fill enclosed holes up to this size; 0 fills all. Each 2D plane uses its own physical pixel area.")


class PostprocessPresenter:
    def __init__(self, parent):
        self.parent = parent
        self.controls = parent.panel.postprocessing
        self.controls.apply.clicked.connect(self.apply)

    def refresh(self, active, reason):
        self.controls.setVisible(active)
        self.controls.apply.setEnabled(active and not reason and self.parent.service.stroke is None)

    def apply(self):
        p, controls = self.parent, self.controls
        p.disarm()
        p.window._activate_segmentation_tool()
        job, error_text = None, None
        try:
            job = p.tools.prepare_postprocess(p.window.controller.active_cell_id(),
                operation=controls.operation.currentData(), scope=controls.scope.currentData(),
                orientation=controls.orientation.currentData(), radius_mm=controls.radius.value(),
                size_limit=controls.limit.value())
            p.refresh()
            result = run_effect_task(p.window, job.request, calculate_postprocess)
            count = p.tools.accept_effect(job, result)
            p.tools.apply_effect(job.draft.target.cell_id)
            controls.summary.setText(f"Changed {count:,} voxels. " + ("Undo reverts this edit." if count else "No changes needed."))
        except (ValueError, KeyError, MemoryError, OSError) as error:
            if job is None or p.service.stroke is job.draft:
                p.service.cancel_stroke()
            error_text = str(error) or "Insufficient memory; use a smaller extent"
            p.tools.changed(preview=True)
        p.refresh()
        if error_text:
            controls.summary.setText(error_text)
            p.panel.status.setText(error_text)
