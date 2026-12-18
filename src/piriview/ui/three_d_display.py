"""Tabbed, VTK-free controls for the detached renderer; typed intentions only."""
from dataclasses import replace

from PySide6.QtCore import Signal, Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout,
                              QHBoxLayout, QLabel, QPushButton, QSizePolicy, QWidget,
                              QTabWidget, QScrollArea, QVBoxLayout)

from piriview.rendering.window_level import CT_WINDOW_PRESETS, preset_name_for_window
from piriview.three_d.models import FULL_CROP, SceneState
from piriview.three_d.volume import CT_VOLUME_PRESETS
from piriview.ui.icons import set_button_icon


class ThreeDDisplayControls(QWidget):
    changed = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._state = SceneState()
        self._refreshing = False
        layout = QVBoxLayout(self); layout.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget(); layout.addWidget(self.tabs)
        self.forms = {}
        for name in ('CT', 'Crop', 'Cut plane', 'Segments'):
            page = QWidget(); page_layout = QVBoxLayout(page)
            form = QFormLayout(); page_layout.addLayout(form); page_layout.addStretch(1)
            form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
            form.setFormAlignment(Qt.AlignmentFlag.AlignTop)
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setWidget(page)
            scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            self.tabs.addTab(scroll, name); self.forms[name] = form
        form = self.forms['Cut plane']
        self.clip = QCheckBox('Clip CT and surfaces')
        self.clip.setToolTip('Hide one side of the CT and selected surfaces without changing source voxels.')
        self.clip.toggled.connect(lambda value: self._change(clip_enabled=value))
        self.flip = QPushButton('Flip side'); set_button_icon(self.flip, 'flip')
        self.flip.setToolTip('Reverse which side of the cut plane remains visible')
        self.flip.setAccessibleName('Flip cutaway side')
        self.flip.clicked.connect(lambda: self._change(keep_positive=not self._state.keep_positive))
        row = QWidget(); line = QHBoxLayout(row); line.setContentsMargins(0, 0, 0, 0)
        line.addWidget(self.clip); line.addWidget(self.flip)
        form.addRow(row)
        self.cap = QComboBox(); self.cap.addItem('Selected segments only', 'segments'); self.cap.addItem('Full image plane', 'full')
        self.cap.setAccessibleName('Cut face extent')
        self.cap.setToolTip('Restrict the face to selected labels, including their holes, or show the full rectangular plane')
        self.cap.currentIndexChanged.connect(lambda: self._change(cap_mode=self.cap.currentData()))
        form.addRow('Cut face', self.cap)
        self.preset = QComboBox(); self.preset.addItem('Source default', None)
        for item in CT_WINDOW_PRESETS:
            if item.name not in ('Abdomen', 'CNS'):
                self.preset.addItem(item.name, (item.center, item.width))
        self.preset.addItem('Custom', 'custom')
        self.preset.setAccessibleName('3D image window preset')
        self.preset.setToolTip('Numeric display presets only; generic images are not relabelled as CT or HU')
        self.preset.activated.connect(self._preset_changed)
        form.addRow('Image preset', self.preset)
        self.center = self._spin(-1e12, 1e12, '3D window level')
        self.width = self._spin(1, 1e12, '3D window width')
        self.center.editingFinished.connect(self._window_changed)
        self.width.editingFinished.connect(self._window_changed)
        form.addRow('Level', self.center); form.addRow('Width', self.width)
        form = self.forms['CT']
        self.volume_visible = QCheckBox('Show CT volume')
        self.volume_visible.setAccessibleName('Show CT volume')
        self.volume_visible.setToolTip(
            'Render the reviewed scalar source as a CT volume. For generic NIfTI images, confirm that values are HU before using CT presets.'
        )
        self.volume_visible.toggled.connect(lambda value: self._change(volume_visible=value))
        form.addRow(self.volume_visible)
        self.volume_mode = QComboBox()
        for name, key in (('Composite', 'composite'), ('MIP (maximum)', 'mip'), ('MinIP (minimum)', 'minip')):
            self.volume_mode.addItem(name, key)
        self.volume_mode.setAccessibleName('CT rendering mode')
        self.volume_mode.setToolTip('One rendering mode at a time; projections do not identify feature depth')
        self.volume_mode.currentIndexChanged.connect(lambda: self._change(volume_mode=self.volume_mode.currentData()))
        form.addRow('CT mode', self.volume_mode)
        self.projection_note = QLabel('Projection: no feature depth. MinIP may be dominated by exterior air; crop to the region of interest.')
        self.projection_note.setWordWrap(True)
        form.addRow(self.projection_note)
        self.projection_center = self._spin(-1e12, 1e12, 'CT projection level')
        self.projection_width = self._spin(1, 1e12, 'CT projection width')
        for spin in (self.projection_center, self.projection_width):
            spin.editingFinished.connect(lambda: self._change(
                projection_center=self.projection_center.value(), projection_width=self.projection_width.value()))
        form.addRow('Projection level', self.projection_center)
        form.addRow('Projection width', self.projection_width)
        self.volume_preset = QComboBox()
        for item in CT_VOLUME_PRESETS:
            self.volume_preset.addItem(item.name, item.key)
        self.volume_preset.setAccessibleName('CT volume preset')
        self.volume_preset.setToolTip('Display-only CT transfer function; it does not segment or classify tissue')
        self.volume_preset.currentIndexChanged.connect(
            self._volume_preset_changed)
        form.addRow('CT preset', self.volume_preset)
        self.volume_opacity = self._spin(0, 100, 'CT volume opacity', 0)
        self.volume_opacity.setSuffix(' %')
        self.volume_opacity.setToolTip('Scale CT volume opacity without changing source values or surface opacity')
        self.volume_opacity.valueChanged.connect(
            lambda value: self._change(volume_opacity=value / 100))
        form.addRow('CT opacity', self.volume_opacity)
        self.volume_quality = QComboBox()
        for name, key in (('Interactive', 'interactive'), ('Balanced', 'balanced'), ('High', 'high')):
            self.volume_quality.addItem(name, key)
        self.volume_quality.setAccessibleName('CT volume quality')
        self.volume_quality.setToolTip('Choose ray sampling quality; Interactive is faster and High uses finer sampling')
        self.volume_quality.currentIndexChanged.connect(
            lambda: self._change(volume_quality=self.volume_quality.currentData()))
        form.addRow('CT quality', self.volume_quality)
        form = self.forms['Crop']
        self.crop_enabled = QCheckBox('Crop CT volume only')
        self.crop_enabled.setToolTip('Display-only native-axis box. Surfaces, cut face, saved masks and 2D views are unchanged.')
        self.crop_enabled.toggled.connect(lambda value: self._change(crop_enabled=value))
        form.addRow(self.crop_enabled)
        self.crop_box_visible = QCheckBox('Show crop handles in 3D')
        self.crop_box_visible.setToolTip('Drag a face handle in the 3D window; release to apply. Sheared sources use numeric bounds only.')
        self.crop_box_visible.toggled.connect(lambda value: self._change(crop_box_visible=value))
        form.addRow(self.crop_box_visible)
        self.crop_spins = []
        for axis in 'XYZ':
            row = QWidget(); line = QHBoxLayout(row); line.setContentsMargins(0, 0, 0, 0)
            for side in ('minimum', 'maximum'):
                spin = self._spin(0, 100, f'CT crop native {axis} {side}', 2)
                spin.setSuffix(' %'); spin.editingFinished.connect(self._crop_changed)
                self.crop_spins.append(spin); line.addWidget(spin)
            form.addRow(f'Crop {axis} min/max', row)
        self.crop_reset = QPushButton('Reset CT crop'); set_button_icon(self.crop_reset, 'reset')
        self.crop_reset.setAccessibleName('Reset CT crop')
        self.crop_reset.setToolTip('Restore the full CT extent without changing masks, cutaway or camera')
        self.crop_reset.clicked.connect(lambda: self._change(crop_bounds=FULL_CROP))
        form.addRow(self.crop_reset)
        form = self.forms['Segments']
        self.surface_smoothing = QComboBox()
        for name, key in (('Off', 'off'), ('Light', 'light'), ('Medium', 'medium'), ('Strong', 'strong')):
            self.surface_smoothing.addItem(name, key)
        self.surface_smoothing.setAccessibleName('3D surface smoothing')
        self.surface_smoothing.setToolTip('Smooth only the derived display mesh; segmentation voxels and measurements stay unchanged.')
        self.surface_smoothing.currentIndexChanged.connect(
            lambda: self._change(surface_smoothing=self.surface_smoothing.currentData()))
        form.addRow('Smoothing', self.surface_smoothing)
        self.surface_decimation = self._spin(0, 90, '3D triangle reduction', 0)
        self.surface_decimation.setSuffix(' %'); self.surface_decimation.setSingleStep(5)
        self.surface_decimation.setToolTip('Reduce triangles only in the derived display mesh; full-resolution masks and exports are unchanged.')
        self.surface_decimation.valueChanged.connect(
            lambda value: self._change(surface_decimation=value / 100))
        form.addRow('Reduce triangles', self.surface_decimation)
        self.global_opacity = self._spin(0, 100, 'All surface opacity', 0)
        self.global_opacity.setSuffix(' %')
        self.global_opacity.setToolTip('Multiplies each segment surface opacity; the cut face stays opaque')
        self.global_opacity.valueChanged.connect(lambda value: self._change(surface_opacity=value / 100))
        form.addRow('All surfaces', self.global_opacity)
        self.label = QComboBox(); self.label.setAccessibleName('Opacity segment')
        self.label.currentIndexChanged.connect(self._label_changed)
        self.label_opacity = self._spin(0, 100, 'Selected surface opacity', 0)
        self.label_opacity.setSuffix(' %')
        self.label_opacity.valueChanged.connect(self._opacity_changed)
        form.addRow('Segment', self.label); form.addRow('Surface opacity', self.label_opacity)
        for combo in (self.cap, self.preset, self.volume_mode, self.volume_preset,
                      self.volume_quality, self.surface_smoothing, self.label):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(8)
            combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    @staticmethod
    def _spin(low, high, name, decimals=2):
        spin = QDoubleSpinBox(); spin.setRange(low, high); spin.setDecimals(decimals)
        spin.setAccessibleName(name); spin.setKeyboardTracking(False)
        spin.setMinimumWidth(75)
        spin.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        return spin

    def bind(self, state, labels, has_image, defaults=(50., 400.)):
        self._refreshing = True
        try:
            self._state = state
            self.clip.setChecked(state.clip_enabled); self.flip.setEnabled(state.clip_enabled)
            self.flip.setText('Flip side')
            self.flip.setToolTip(('Retaining the positive tilted-normal side.' if state.keep_positive else
                                 'Retaining the negative tilted-normal side.') if state.cut_oblique else
                                ('Retaining higher source indices.' if state.keep_positive else 'Retaining lower source indices.'))
            self.cap.setCurrentIndex(self.cap.findData(state.cap_mode))
            center, width = defaults if state.window_center is None else (state.window_center, state.window_width)
            self.center.setValue(center); self.width.setValue(width)
            preset = 'Source default' if state.window_center is None else preset_name_for_window(center, width) or 'Custom'
            self.preset.setCurrentText(preset)
            for widget in (self.center, self.width, self.preset):
                widget.setEnabled(has_image and state.cut_mode == 'image')
            self.volume_visible.setChecked(state.volume_visible)
            self.volume_visible.setEnabled(has_image)
            self.volume_mode.setCurrentIndex(self.volume_mode.findData(state.volume_mode))
            self.projection_center.setValue(state.projection_center)
            self.projection_width.setValue(state.projection_width)
            projection = state.volume_mode != 'composite'
            self.projection_note.setVisible(projection)
            for widget in (self.projection_center, self.projection_width):
                widget.setEnabled(has_image and projection)
                self.forms['CT'].setRowVisible(widget, projection)
            self.crop_enabled.setChecked(state.crop_enabled)
            self.crop_box_visible.setChecked(state.crop_box_visible)
            for spin, value in zip(self.crop_spins, state.crop_bounds):
                spin.setValue(value * 100)
                spin.setEnabled(has_image and state.crop_enabled)
            self.crop_box_visible.setEnabled(has_image and state.crop_enabled)
            self.crop_enabled.setEnabled(has_image); self.crop_reset.setEnabled(has_image)
            self.volume_preset.setCurrentIndex(self.volume_preset.findData(state.volume_preset))
            self.volume_opacity.setValue(state.volume_opacity * 100)
            self.volume_quality.setCurrentIndex(self.volume_quality.findData(state.volume_quality))
            for widget in (self.volume_mode, self.volume_preset, self.volume_opacity, self.volume_quality):
                widget.setEnabled(has_image)
            self.global_opacity.setValue(state.surface_opacity * 100)
            self.surface_smoothing.setCurrentIndex(self.surface_smoothing.findData(state.surface_smoothing))
            self.surface_decimation.setValue(state.surface_decimation * 100)
            self.surface_smoothing.setEnabled(bool(labels)); self.surface_decimation.setEnabled(bool(labels))
            selected = self.label.currentData()
            self.label.clear()
            for label in labels:
                self.label.addItem(f'{label.value}: {label.name}', label.value)
            self.label.setCurrentIndex(max(0, self.label.findData(selected)))
            self.label_opacity.setEnabled(bool(labels))
            self.label_opacity.setValue(dict(state.label_opacities).get(self.label.currentData(), 1.) * 100)
        finally:
            self._refreshing = False

    def _change(self, **changes):
        if not self._refreshing:
            self.changed.emit(replace(self._state, **changes))

    def _volume_preset_changed(self):
        key = self.volume_preset.currentData()
        if key is not None:
            center, width = {'lung': (-600., 1500.), 'soft_tissue': (50., 400.), 'bone': (500., 2000.)}[key]
            self._change(volume_preset=key, projection_center=center, projection_width=width)

    def _crop_changed(self):
        if self._refreshing:
            return
        bounds = tuple(spin.value() / 100 for spin in self.crop_spins)
        if any(bounds[i] >= bounds[i + 1] for i in (0, 2, 4)):
            # An invalid edit never escapes as an intention or collapses a box.
            for spin, value in zip(self.crop_spins, self._state.crop_bounds):
                spin.setValue(value * 100)
            return
        self._change(crop_bounds=bounds)

    def _preset_changed(self):
        value = self.preset.currentData()
        if value != 'custom':
            center, width = (None, None) if value is None else value
            self._change(window_center=center, window_width=width)

    def _window_changed(self):
        if not self._refreshing:
            self._change(window_center=self.center.value(), window_width=self.width.value())

    def _label_changed(self):
        if not self._refreshing:
            self.label_opacity.blockSignals(True)
            self.label_opacity.setValue(dict(self._state.label_opacities).get(self.label.currentData(), 1.) * 100)
            self.label_opacity.blockSignals(False)

    def _opacity_changed(self, value):
        if not self._refreshing and self.label.currentData() is not None:
            opacities = dict(self._state.label_opacities)
            opacities[self.label.currentData()] = value / 100
            self._change(label_opacities=tuple(opacities.items()))
