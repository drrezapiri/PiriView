"""Presentation of imported segment labels for the addressed viewport."""
from piriview.ui.icons import set_button_icon
from piriview.ui.flow_layout import FlowLayout
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (QGroupBox, QListWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QLabel,
    QPushButton, QHBoxLayout, QToolButton, QDoubleSpinBox, QHeaderView, QMenu,
    QComboBox, QWidget, QBoxLayout, QSpinBox, QFormLayout, QSizePolicy, QCheckBox)


class SegmentationControls(QGroupBox):
    visibility_changed = Signal(int, str, object, bool)
    associations_requested = Signal(int, str)
    prediction_details_requested = Signal(object)
    lock_changed = Signal(int, str, object, bool)

    def __init__(self, parent=None):
        super().__init__("Segments", parent)
        self._cell_id = None
        self._signature = None
        self._structure = ()
        self._last_groups = ()
        self._reference_ids = frozenset()
        self._reference_checks = {}
        self._threshold_mode = None
        layout = QVBoxLayout(self)
        create_row = QVBoxLayout()
        self.new_button = QPushButton("+ New segmentation")
        set_button_icon(self.new_button, "add")
        self.new_button.setToolTip('Create a separate segmentation on the selected image')
        self.new_label_button = QPushButton('+ New label')
        set_button_icon(self.new_label_button, 'add')
        self.new_label_button.setToolTip('Add a label inside the selected writable segmentation')
        self.combine_button = QPushButton("Combine…")
        set_button_icon(self.combine_button, "combine")
        self.combine_button.setToolTip("Create one multiclass segmentation from two or more exact-grid segmentations")
        self.combine_button.setAccessibleName("Combine segmentations")
        create_row.addWidget(self.new_button)
        create_row.addWidget(self.new_label_button)
        create_row.addWidget(self.combine_button)
        layout.addLayout(create_row)
        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Mode"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Manual", "manual")
        self.mode_combo.addItem("Semi-automatic", "semi_auto")
        self.mode_combo.addItem("Post-processing", "postprocess")
        self.mode_combo.setToolTip("Choose manual painting, semi-automatic segmentation or mask post-processing")
        self.mode_combo.setAccessibleName("Segmentation mode")
        mode_row.addWidget(self.mode_combo, 1)
        layout.addLayout(mode_row)
        self.effect_tool_combo = QComboBox()
        self.effect_tool_combo.addItem("Threshold brush", "brush")
        self.effect_tool_combo.addItem("Threshold · slice / 3D", "threshold")
        self.effect_tool_combo.addItem("Seeded grow · 2D", "seeded")
        self.effect_tool_combo.addItem("Seeded grow · 3D", "seeded3d")
        self.effect_tool_combo.addItem("Magnetic contours", "magnetic")
        self.effect_tool_combo.setAccessibleName("Semi-automatic segmentation tool")
        layout.addWidget(self.effect_tool_combo)
        self.tool_group = QGroupBox("Manual painting")
        self.tool_group.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        tool_layout = QVBoxLayout(self.tool_group)
        layout.addWidget(self.tool_group)
        self.brush_widget = QWidget()
        brush_layout = QVBoxLayout(self.brush_widget)
        brush_layout.setContentsMargins(0, 0, 0, 0)
        tool_layout.addWidget(self.brush_widget)
        self.tools_layout = QBoxLayout(QBoxLayout.Direction.TopToBottom)
        self.brush_button = self.button("Brush", "brush", True)
        self.brush_button.setToolTip("Paint the selected segment; replaces unlocked labels in this labelmap and protects locked regions")
        self.eraser_button = self.button("Eraser", "eraser", True)
        for button in (self.brush_button, self.eraser_button):
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            button.setMinimumHeight(32)
            self.tools_layout.addWidget(button, 1)
        brush_layout.addLayout(self.tools_layout)
        self.brush_size_widget = QWidget()
        tool_layout.addWidget(self.brush_size_widget)
        size_row = QHBoxLayout(self.brush_size_widget)
        size_row.addWidget(QLabel("Diameter"))
        self.diameter = QDoubleSpinBox()
        self.diameter.setRange(.1, 500); self.diameter.setValue(10)
        self.diameter.setDecimals(1); self.diameter.setSuffix(" mm")
        self.diameter.setToolTip("Physical brush / eraser diameter")
        self.diameter.setAccessibleName("Brush diameter in millimetres")
        size_row.addWidget(self.diameter, 1)

        self.threshold_widget = QWidget()
        threshold_layout = QVBoxLayout(self.threshold_widget)
        threshold_layout.setContentsMargins(0, 0, 0, 0)
        self.background_enabled = QCheckBox("Use background")
        self.background_enabled.setChecked(True)
        self.background_enabled.setAccessibleName("Enable background intensity constraint")
        self.background_enabled.hide()
        threshold_layout.addWidget(self.background_enabled)
        self.threshold_range_label = QLabel("Intensity range")
        self.threshold_range_label.setWordWrap(True)
        self.threshold_range_label.setMinimumWidth(0)
        self.threshold_range_label.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        threshold_layout.addWidget(self.threshold_range_label)
        threshold_row = QHBoxLayout()
        self.threshold_minimum = QDoubleSpinBox()
        self.threshold_maximum = QDoubleSpinBox()
        for spin in (self.threshold_minimum, self.threshold_maximum):
            spin.setRange(-1000000000000, 1000000000000)
            spin.setDecimals(1)
            spin.setSingleStep(10)
            spin.setKeyboardTracking(False)
            spin.setMinimumWidth(72)
            spin.setMaximumWidth(150)
        self.threshold_minimum.setValue(-1000)
        self.threshold_maximum.setValue(1000)
        self.threshold_minimum.setAccessibleName("Minimum threshold")
        self.threshold_maximum.setAccessibleName("Maximum threshold")
        threshold_row.addWidget(self.threshold_minimum, 1)
        threshold_row.addWidget(QLabel("to"))
        threshold_row.addWidget(self.threshold_maximum, 1)
        threshold_layout.addLayout(threshold_row)
        self.overlay_range_widget = QWidget()
        overlay_layout = QVBoxLayout(self.overlay_range_widget)
        overlay_layout.setContentsMargins(0,0,0,0)
        self.overlay_enabled = QCheckBox("Use overlay")
        self.overlay_enabled.setAccessibleName("Enable overlay intensity constraint")
        overlay_layout.addWidget(self.overlay_enabled)
        self.overlay_range_label = QLabel()
        self.overlay_range_label.setWordWrap(True)
        self.overlay_range_label.setMinimumWidth(0)
        self.overlay_range_label.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        overlay_layout.addWidget(self.overlay_range_label)
        overlay_row = QHBoxLayout()
        self.overlay_minimum,self.overlay_maximum = QDoubleSpinBox(),QDoubleSpinBox()
        for spin,name in ((self.overlay_minimum,"Minimum overlay threshold"),(self.overlay_maximum,"Maximum overlay threshold")):
            spin.setRange(-1e12,1e12);spin.setDecimals(6);spin.setSingleStep(.01)
            spin.setKeyboardTracking(False);spin.setMinimumWidth(72);spin.setMaximumWidth(150)
            spin.setAccessibleName(name)
            spin.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        self.overlay_maximum.setValue(1.)
        overlay_row.addWidget(self.overlay_minimum,1);overlay_row.addWidget(QLabel("to"))
        overlay_row.addWidget(self.overlay_maximum,1)
        overlay_layout.addLayout(overlay_row)
        self.fusion_range_hint=QLabel("Enabled ranges must both match. At least one must be enabled.")
        self.fusion_range_hint.setWordWrap(True)
        self.fusion_range_hint.setMinimumWidth(0)
        self.fusion_range_hint.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        overlay_layout.addWidget(self.fusion_range_hint)
        self.overlay_range_widget.hide()
        threshold_layout.addWidget(self.overlay_range_widget)
        self.threshold_scope_widget = QWidget()
        scope_layout = QVBoxLayout(self.threshold_scope_widget)
        scope_layout.setContentsMargins(0, 0, 0, 0)
        self.effect_scope = QComboBox()
        for title, value in (("Current slice", "slice"), ("Whole volume", "volume"), ("Slice range", "range")):
            self.effect_scope.addItem(title, value)
        self.effect_scope.setAccessibleName("Segment effect extent")
        scope_layout.addWidget(self.effect_scope)
        self.slice_range_widget = QWidget()
        range_layout = QHBoxLayout(self.slice_range_widget)
        range_layout.setContentsMargins(0, 0, 0, 0)
        self.slice_first, self.slice_last = QSpinBox(), QSpinBox()
        for spin, title in ((self.slice_first, "First source slice"), (self.slice_last, "Last source slice")):
            spin.setRange(1, 1)
            spin.setKeyboardTracking(False)
            spin.setAccessibleName(title)
        range_layout.addWidget(self.slice_first, 1)
        range_layout.addWidget(QLabel("to"))
        range_layout.addWidget(self.slice_last, 1)
        scope_layout.addWidget(self.slice_range_widget)
        self.slice_range_hint = QLabel()
        self.slice_range_hint.setWordWrap(True)
        scope_layout.addWidget(self.slice_range_hint)
        threshold_layout.addWidget(self.threshold_scope_widget)
        self.grow_widget = QWidget()
        grow_layout = QFormLayout(self.grow_widget)
        grow_layout.setContentsMargins(0, 0, 0, 0)
        self.grow_connectivity = QComboBox()
        self.grow_connectivity.addItem("4 (edges)", 4)
        self.grow_connectivity.addItem("8 (+ corners)", 8)
        self.grow_connectivity.setToolTip("4 neighbors share an edge; 8 also includes diagonal corners")
        self.grow_connectivity.setAccessibleName("Seeded growth connectivity")
        grow_layout.addRow("Connectivity", self.grow_connectivity)
        self.grow_contacts = QSpinBox()
        self.grow_contacts.setRange(1, 4)
        self.grow_contacts.setKeyboardTracking(False)
        self.grow_contacts.setAccessibleName("Minimum eligible neighbor contacts")
        self.grow_contacts.setToolTip("Fixed eligible-neighbor support: higher values resist narrow connections. The valid seed is exempt from support only.")
        grow_layout.addRow("Min. contacts", self.grow_contacts)
        self.grow_area = QDoubleSpinBox()
        self.grow_area.setRange(.001, 100000)
        self.grow_area.setDecimals(3)
        self.grow_area.setValue(100)
        self.grow_area.setSuffix(" cm²")
        self.grow_area.setKeyboardTracking(False)
        self.grow_area.setAccessibleName("Maximum physical growth area")
        self.grow_area.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.grow_area.setToolTip("Maximum newly added area per click; existing selected pixels do not spend the allowance. Remove limits the removed area.")
        grow_layout.addRow("Max. area", self.grow_area)
        self.grow_volume = QDoubleSpinBox()
        self.grow_volume.setRange(.001, 100000)
        self.grow_volume.setDecimals(3)
        self.grow_volume.setValue(100)
        self.grow_volume.setSuffix(" mL")
        self.grow_volume.setKeyboardTracking(False)
        self.grow_volume.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.grow_volume.setAccessibleName("Maximum newly added physical volume")
        self.grow_volume.setToolTip("Maximum newly added volume per click. 1 mL = 1000 mm³; 0.001 mL = 1 mm³. Existing selected voxels do not spend the allowance. Remove limits the removed volume.")
        grow_layout.addRow("Max. volume", self.grow_volume)
        threshold_layout.addWidget(self.grow_widget)
        self.smart_seed_widget = QWidget()
        smart = QFormLayout(self.smart_seed_widget)
        smart.setContentsMargins(0, 0, 0, 0)
        self.seed_threshold_mode = QComboBox()
        self.seed_threshold_mode.addItem("Manual HU range", False)
        self.seed_threshold_mode.addItem("Adaptive from seed", True)
        self.seed_growth_mode = QComboBox()
        self.seed_growth_mode.addItem("Free", False)
        self.seed_growth_mode.addItem("Compact / near-spherical", True)
        smart.addRow("Threshold", self.seed_threshold_mode)
        smart.addRow("Growth", self.seed_growth_mode)
        self.seed_shape_strength = QDoubleSpinBox()
        self.seed_shape_strength.setRange(0., 2.)
        self.seed_shape_strength.setSingleStep(.1)
        self.seed_shape_strength.setValue(1.)
        self.seed_shape_strength.setKeyboardTracking(False)
        smart.addRow("Shape strength", self.seed_shape_strength)
        self.seed_preview = QCheckBox("Preview before Apply")
        self.seed_preview.setChecked(True)
        smart.addRow(self.seed_preview)
        self.seed_list = QListWidget()
        self.seed_list.setMaximumHeight(120)
        self.seed_list.setAccessibleName("Preview seeds and HU ranges")
        smart.addRow(self.seed_list)
        self.seed_remove = QPushButton("Remove selected seed")
        self.seed_undo = QPushButton("Undo last seed")
        smart.addRow(self.seed_remove, self.seed_undo)
        self.seed_reset_hu = QPushButton("Re-estimate all seed ranges")
        smart.addRow(self.seed_reset_hu)
        self.seed_estimate = QLabel()
        self.seed_estimate.setWordWrap(True)
        smart.addRow(self.seed_estimate)
        self.smart_accept = QPushButton("Accept preview")
        self.smart_cancel = QPushButton("Cancel preview")
        smart.addRow(self.smart_accept, self.smart_cancel)
        for widget, title in ((self.seed_threshold_mode, "Seeded 3D threshold mode"),
                              (self.seed_growth_mode, "Seeded 3D growth mode"),
                              (self.seed_shape_strength, "Smart seed shape strength")):
            widget.setAccessibleName(title)
        threshold_layout.addWidget(self.smart_seed_widget)
        self.effect_actions_widget = QWidget()
        actions_layout = QVBoxLayout(self.effect_actions_widget)
        actions_layout.setContentsMargins(0, 0, 0, 0)
        effect_row = QHBoxLayout()
        self.effect_apply_button = QPushButton("Apply slice")
        set_button_icon(self.effect_apply_button, "check")
        self.effect_apply_button.setToolTip("Apply thresholding to the current native slice as one undoable edit")
        self.effect_apply_button.setAccessibleName("Apply current-slice threshold")
        self.effect_operation = QComboBox()
        self.effect_operation.addItem("Add", False)
        self.effect_operation.addItem("Remove", True)
        self.effect_operation.setAccessibleName("Current-slice threshold operation")
        self.effect_operation.setToolTip("Add replaces unlocked labels; Remove affects only the selected segment")
        effect_row.addWidget(self.effect_apply_button, 1)
        self.seed_button = self.button("Pick seed", "crosshair", True)
        self.seed_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.seed_button.setToolTip("Each image click applies one connected growth edit; Undo reverts it")
        effect_row.addWidget(self.seed_button, 1)
        effect_row.addWidget(self.effect_operation)
        actions_layout.addLayout(effect_row)
        self.effect_summary = QLabel()
        self.effect_summary.setWordWrap(True)
        actions_layout.addWidget(self.effect_summary)
        threshold_layout.addWidget(self.effect_actions_widget)
        self.threshold_widget.setVisible(False)
        tool_layout.addWidget(self.threshold_widget)
        from piriview.ui.segment_contours import ContourControls
        self.contours = ContourControls()
        self.contours.hide()
        tool_layout.addWidget(self.contours)
        from piriview.ui.segment_postprocessing import PostprocessControls
        self.postprocessing = PostprocessControls()
        self.postprocessing.hide()
        tool_layout.addWidget(self.postprocessing)
        self.associations_button = QPushButton("Associated series…")
        set_button_icon(self.associations_button, "link")
        self.associations_button.clicked.connect(self._edit_associations)
        layout.addWidget(self.associations_button)
        self.prediction_details_button = self.button('Segmentation details…', 'info')
        self.prediction_details_button.setAccessibleName('Selected segment details')
        self.prediction_details_button.setToolTip('Segmentation details: selected segment origin, creator and its AI prediction history when applicable.')
        self.prediction_details_button.setEnabled(False)
        self.prediction_details_button.clicked.connect(self._prediction_details)
        self.empty_label = QLabel("No segmentation selected")
        self.empty_label.setToolTip("Create a segment on the selected image, or use Open to import a mask")
        self.empty_label.setWordWrap(True)
        layout.addWidget(self.empty_label)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Segment / visibility", "Lock"])
        self.tree.setIndentation(12)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.tree.setColumnWidth(1, 44)
        self.tree.setMinimumHeight(180)
        self.tree.itemChanged.connect(self._changed)
        self.tree.currentItemChanged.connect(self._details_selection_changed)
        layout.addWidget(self.tree, 1)
        self.tree.setToolTip("Visibility is shared across this image’s views. Slabs show labels on the centre plane.")
        actions = FlowLayout(spacing=4)
        self.rename_button = self.button("Rename segment", "edit")
        self.color_button = self.button("Segment color", "color")
        self.delete_button = self.button("Delete segment", "clear")
        self.undo_button = self.button("Undo segmentation action", "undo")
        self.redo_button = self.button("Redo segmentation action", "redo")
        for index, button in enumerate((self.rename_button, self.color_button,
                self.delete_button, self.undo_button, self.redo_button,
                self.prediction_details_button)):
            button.setFixedSize(32, 32)
            actions.addWidget(button)
        layout.addLayout(actions)
        self.elements_button = QPushButton("Elements…")
        set_button_icon(self.elements_button, "elements")
        self.elements_button.setToolTip("Inspect six-connected regions; move selected elements into an existing or new segment, or delete them")
        layout.addWidget(self.elements_button)
        self.export_button = QPushButton("Export segmentation…")
        set_button_icon(self.export_button, "save")
        self.export_button.setToolTip("Export the original-grid labelmap as NIfTI or NRRD")
        self.export_button.setAccessibleName("Export segmentation")
        self.export_menu = QMenu(self.export_button)
        self.export_full_action = self.export_menu.addAction("Complete multiclass labelmap…")
        self.export_selected_action = self.export_menu.addAction("Selected segment as binary mask…")
        self.export_menu.addSeparator()
        self.export_pair_full_action = self.export_menu.addAction("Image + multiclass mask (AI training)…")
        self.export_pair_selected_action = self.export_menu.addAction("Image + selected binary mask (AI training)…")
        self.export_button.setMenu(self.export_menu)
        layout.addWidget(self.export_button)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.set_state(None, ())

    def set_threshold_mode(self, enabled, units="intensity"):
        self.threshold_widget.setVisible(bool(enabled))
        # Preserve manual list space with Windows font metrics; bulk effects use
        # their own compact settings rather than adding permanent palette height.
        self.tool_group.layout().setContentsMargins(6, 6 if enabled else 0, 6, 6 if enabled else 0)
        self.effect_tool_combo.setVisible(bool(enabled))
        postprocess = self.mode_combo.currentData() == "postprocess"
        tool = "postprocess" if postprocess else self.effect_tool_combo.currentData() if enabled else "brush"
        self.tool_group.setTitle({"brush": "Threshold brush" if enabled else "Manual painting",
                                  "threshold": "Threshold · Apply", "seeded": "Seeded 2D · click to apply",
                                  "seeded3d": "Seeded 3D · click to preview" if
                                      self.seed_preview.isChecked()
                                      else "Seeded 3D · click to apply",
                                  "magnetic": "Magnetic · key contours",
                                  "postprocess": "Post-processing"}[tool])
        self.postprocessing.setVisible(postprocess)
        self.contours.setVisible(tool == "magnetic")
        self.threshold_widget.setVisible(enabled and tool != "magnetic")
        self.brush_widget.setVisible(tool == "brush")
        self.brush_size_widget.setVisible(tool == "brush" or tool == "seeded3d" and self.seed_threshold_mode.currentData())
        self.diameter.setToolTip(f"{units} sampling diameter only; growth is limited by Max. volume" if tool == "seeded3d" else "Physical brush / eraser diameter")
        self.seed_threshold_mode.setItemText(0, "Manual HU range" if units == "HU" else f"Manual range ({units})")
        self.seed_list.setAccessibleName(f"Preview seeds and ranges ({units})")
        self.threshold_scope_widget.setVisible(tool in ("threshold", "seeded3d"))
        self.slice_range_widget.setVisible(self.effect_scope.currentData() == "range")
        self.slice_range_hint.setVisible(self.effect_scope.currentData() == "range")
        self.grow_widget.setVisible(tool in ("seeded", "seeded3d"))
        self.smart_seed_widget.setVisible(tool == "seeded3d")
        compact = self.seed_growth_mode.currentData()
        self.smart_seed_widget.layout().setRowVisible(self.seed_shape_strength, compact)
        self.seed_reset_hu.setVisible(bool(self.seed_threshold_mode.currentData()))
        smart_enabled = self.seed_preview.isChecked()
        self.smart_accept.setVisible(smart_enabled)
        self.smart_cancel.setVisible(smart_enabled)
        self.seed_list.setVisible(smart_enabled)
        self.seed_remove.setVisible(smart_enabled)
        self.seed_undo.setVisible(smart_enabled)
        self.seed_button.setToolTip("Add a seed to the temporary preview" if smart_enabled and tool == "seeded3d" else "Each click applies one connected edit")
        self.grow_widget.layout().setRowVisible(self.grow_area, tool == "seeded")
        self.grow_widget.layout().setRowVisible(self.grow_volume, tool == "seeded3d")
        self.effect_actions_widget.setVisible(tool != "brush")
        self.seed_button.setVisible(tool in ("seeded", "seeded3d"))
        self.effect_apply_button.setVisible(tool == "threshold")
        scope = self.effect_scope.currentData()
        self.effect_apply_button.setText({"slice": "Apply slice", "volume": "Apply 3D", "range": "Apply range"}[scope])
        self.effect_apply_button.setAccessibleName("Apply threshold " + scope)
        self.effect_apply_button.setToolTip("Apply the original source range as one undoable edit")
        self.effect_operation.setAccessibleName("Segment effect operation")
        self.threshold_widget.updateGeometry()
        self.tool_group.layout().invalidate()
        self.tool_group.updateGeometry()
        self.threshold_range_label.setText("HU range" if units == "HU" else
            "Intensity range" if units in ("intensity", "source values") else f"Intensity range ({units})")
        if self._threshold_mode == bool(enabled):
            return
        self._threshold_mode = bool(enabled)
        if enabled:
            labels = ((self.brush_button, "Threshold Brush +", "brush",
                       "Add only source pixels inside the circular brush and inclusive threshold range"),
                      (self.eraser_button, "Threshold Brush −", "eraser",
                       "Remove only selected-segment pixels inside the circular brush and inclusive threshold range"))
        else:
            labels = ((self.brush_button, "Brush", "brush",
                       "Paint the selected segment; replaces unlocked labels and protects locked regions"),
                      (self.eraser_button, "Eraser", "eraser",
                       "Erase only the selected segment"))
        for button, text, icon, tooltip in labels:
            button.setText(text)
            button.setAccessibleName(text)
            button.setToolTip(tooltip)
            set_button_icon(button, icon)

    def set_fusion_intensity_sources(self, sources):
        self.background_enabled.setVisible(sources is not None)
        self.overlay_range_widget.setVisible(sources is not None)
        for spin,which in ((self.threshold_minimum,"Minimum"),(self.threshold_maximum,"Maximum")):
            spin.setEnabled(sources is None or self.background_enabled.isChecked())
            spin.setAccessibleName(which+(" background threshold" if sources else " threshold"))
        for spin in (self.overlay_minimum,self.overlay_maximum):
            spin.setEnabled(self.overlay_enabled.isChecked())
        if sources is not None:
            for label,(role,name,units,identity) in zip((self.threshold_range_label,self.overlay_range_label),sources):
                label.setText(f"{role} — {name}\n{units}")
                label.setToolTip(f"{role}: {name}\nOriginal numerical values: {units}\n{identity}")

    @staticmethod
    def button(text, icon, checkable=False):
        button = QToolButton()
        button.setText(text); button.setCheckable(checkable)
        set_button_icon(button, icon, icon_only=True)
        return button

    def set_state(self, cell_id, groups):
        self._cell_id = cell_id
        self._last_groups = tuple(groups)
        self.empty_label.setVisible(not groups)
        self.tree.setVisible(bool(groups))
        signature = self._last_groups
        if signature == self._signature:
            return
        self._signature = signature
        structure = tuple((identity, tuple(label.value for label in labels))
                          for identity, name, association, labels, creator in groups)
        self.tree.blockSignals(True)
        try:
            rebuild = structure != self._structure
            if rebuild:
                self.tree.clear()
            checks = {}
            for group_index, (segmentation_id, name, association, labels, creator) in enumerate(groups):
                root = QTreeWidgetItem(self.tree) if rebuild else self.tree.topLevelItem(group_index)
                root.setText(0, name)
                root.setData(0, Qt.ItemDataRole.UserRole, segmentation_id)
                root.setToolTip(0, f"{association}\nCreated by: {creator.display_name}")
                for label_index, label in enumerate(labels):
                    item = QTreeWidgetItem(root) if rebuild else root.child(label_index)
                    item.setText(0, f"{label.value}: {label.name}")
                    item.setToolTip(0, f"{label.value}: {label.name} — show or hide this segment\nCreated by: {label.created_by.display_name}")
                    item.setData(0, Qt.ItemDataRole.UserRole, (segmentation_id, label.value))
                    item.setCheckState(0, Qt.CheckState.Checked if label.visible else Qt.CheckState.Unchecked)
                    item.setCheckState(1, Qt.CheckState.Checked if label.locked else Qt.CheckState.Unchecked)
                    checks[(segmentation_id, label.value)] = (label.visible, label.locked)
                    if segmentation_id in self._reference_ids:
                        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                        item.setToolTip(1, 'Reference only: this supplied segmentation cannot be edited')
                    else:
                        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                        item.setToolTip(1, "Lock protects this segment from painting, erasing, deletion and additive overlap")
                    swatch = QPixmap(12, 12)
                    swatch.fill(QColor(*label.color))
                    item.setIcon(0, QIcon(swatch))
                if rebuild:
                    root.setExpanded(True)
            # A visibility notification can arrive inside itemChanged. Updating
            # in place preserves the emitting item, expansion and selection.
            self._structure = structure
            self._reference_checks = checks
        finally:
            self.tree.blockSignals(False)
        self._details_selection_changed()

    def set_reference_masks(self, segmentation_ids):
        self._reference_ids = frozenset(segmentation_ids)
        self._signature = None
        self.set_state(self._cell_id, self._last_groups)

    def _changed(self, item, column):
        identity = item.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(identity, tuple) and self._cell_id is not None:
            if identity[0] in self._reference_ids and column == 1:
                states = self._reference_checks.get(identity)
                if states is not None:
                    self.tree.blockSignals(True)
                    try:
                        expected = states[column]
                        item.setCheckState(column, Qt.CheckState.Checked if expected else Qt.CheckState.Unchecked)
                    finally:
                        self.tree.blockSignals(False)
                self.status.setText('Reference-only segmentation cannot be edited')
                return
            signal = self.lock_changed if column == 1 else self.visibility_changed
            signal.emit(self._cell_id, identity[0], identity[1], item.checkState(column) == Qt.CheckState.Checked)

    def _edit_associations(self):
        item = self.tree.currentItem()
        identity = item.data(0, Qt.ItemDataRole.UserRole) if item is not None else ""
        if isinstance(identity, tuple):
            identity = identity[0]
        if self._cell_id is not None:
            self.associations_requested.emit(self._cell_id, identity or "")

    def _prediction_details(self):
        item = self.tree.currentItem()
        identity = item.data(0, Qt.ItemDataRole.UserRole) if item is not None else ''
        if isinstance(identity, tuple):
            self.prediction_details_requested.emit(identity)

    def _details_selection_changed(self, *_):
        item = self.tree.currentItem()
        identity = item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None
        self.prediction_details_button.setEnabled(isinstance(identity, tuple))
