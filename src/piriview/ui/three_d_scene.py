"""Detached-window controls over a read-only patient scene snapshot."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QHBoxLayout,
    QLabel, QListWidget, QListWidgetItem, QPushButton, QSlider, QWidget, QVBoxLayout, QScrollArea)

from piriview.three_d.models import FULL_CROP
from piriview.ui.icons import set_button_icon
from piriview.ui.opacity_curve import OpacityCurveEditor
from piriview.ui.three_d_display import ThreeDDisplayControls


class ThreeDSceneControls(ThreeDDisplayControls):
    interaction_started = Signal()
    interaction_finished = Signal()
    rotation_toggled = Signal(bool)
    rotation_settings_changed = Signal(float, int)
    rotation_center_pick_requested = Signal(bool)
    rotation_center_plane_requested = Signal()
    rotation_center_reset_requested = Signal()
    video_requested = Signal(object)
    def __init__(self, data, parent=None):
        super().__init__(parent)
        self.data = data
        plane = QWidget(); form = QFormLayout(plane); form.setContentsMargins(0, 0, 0, 0)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.source = QComboBox(); self.source.setAccessibleName('3D cut plane source')
        self.source.addItem('Segmentation labels', ('segmentation', None))
        for source in data.images:
            self.source.addItem('Image — ' + (source.name or 'associated image'), ('image', source.dataset_id))
        self.source.setMinimumContentsLength(8)
        self.source.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.source.currentIndexChanged.connect(self._source_changed)
        form.addRow('Source', self.source)
        self.orientation = QComboBox(); self.orientation.setAccessibleName('3D base orientation')
        for name in ('axial', 'coronal', 'sagittal'):
            self.orientation.addItem(name.title(), name)
        self.orientation.currentIndexChanged.connect(self._orientation_changed)
        self.orientation.setToolTip('Start from a native source orientation; changing it resets tilt and offset.')
        form.addRow('Base plane', self.orientation)
        row = QWidget(); line = QHBoxLayout(row); line.setContentsMargins(0, 0, 0, 0)
        self.position = QSlider(Qt.Orientation.Horizontal)
        self.position.setAccessibleName('3D base slice'); self.position.setTracking(True)
        self.position.sliderPressed.connect(self.interaction_started)
        self.position.sliderReleased.connect(self.interaction_finished)
        self.position.valueChanged.connect(lambda value: self._change(cut_index=value))
        self.position_label = QLabel(); line.addWidget(self.position, 1); line.addWidget(self.position_label)
        form.addRow('Base slice', row)
        self.cut_visible = QCheckBox('Show cut face')
        self.cut_visible.toggled.connect(lambda value: self._change(cut_visible=value))
        form.addRow(self.cut_visible)
        self.oblique = QCheckBox('Oblique cutaway')
        self.oblique.setToolTip('Tilt about the centre of the base slice; source grids and 2D navigation stay unchanged.')
        self.oblique.toggled.connect(lambda value: self._change(cut_oblique=value))
        form.addRow(self.oblique)
        self.handles = QCheckBox('Show plane handles in 3D')
        self.handles.setToolTip('Available whenever the cut face or clipping is active. Drag to move or rotate; manipulating a native plane switches it to oblique mode. Updates are live.')
        self.handles.toggled.connect(lambda value: self._change(cut_handles=value))
        form.addRow(self.handles)
        self.tilt_horizontal = self._spin(-180, 180, 'Cut plane horizontal tilt', 1)
        self.tilt_vertical = self._spin(-90, 90, 'Cut plane vertical tilt', 1)
        for name, spin in (('Tilt horizontal', self.tilt_horizontal), ('Tilt vertical', self.tilt_vertical)):
            spin.setSuffix(' °'); spin.setSingleStep(1)
            spin.editingFinished.connect(self._tilt_changed); form.addRow(name, spin)
        self.tilt_horizontal.setToolTip('First rotation about the base plane horizontal axis, in degrees.')
        self.tilt_vertical.setToolTip('Second rotation about the tilted vertical axis, in degrees.')
        self.offset = self._spin(-1e6, 1e6, 'Cut plane normal offset', 2)
        self.offset.setSuffix(' mm'); self.offset.setSingleStep(1)
        self.offset.setToolTip('Move along the tilted positive normal; Flip side does not move the cut face.')
        self.offset.editingFinished.connect(lambda: self._change(cut_offset=self.offset.value()))
        form.addRow('Normal offset', self.offset)
        self.reset_plane = QPushButton('Reset tilt / offset'); set_button_icon(self.reset_plane, 'reset')
        self.reset_plane.setAccessibleName('Reset oblique tilt and offset')
        self.reset_plane.setToolTip('Return to the current base slice without changing the camera or crop.')
        self.reset_plane.clicked.connect(lambda: self._change(cut_tilt=(0., 0.), cut_offset=0.))
        form.addRow(self.reset_plane)
        self.forms['Cut plane'].insertRow(0, plane)
        self.labels = QListWidget(); self.labels.setAccessibleName('3D visible segments')
        self.labels.setFixedHeight(150)
        for label in data.labels:
            item = QListWidgetItem(f'{label.value}: {label.name}')
            item.setData(Qt.ItemDataRole.UserRole, label.value)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            swatch = QPixmap(12, 12); swatch.fill(QColor(*label.color))
            item.setIcon(QIcon(swatch)); self.labels.addItem(item)
        self.labels.itemChanged.connect(self._labels_changed)
        self.forms['Segments'].insertRow(0, self.labels)
        self.crop_notice = QLabel(); self.crop_notice.setWordWrap(True)
        self.crop_notice.hide(); self.forms['Crop'].addRow(self.crop_notice)
        self._build_pet_controls()
        self._build_heatmap_controls()
        self._build_animation_controls()
        self.bind_scene(data.state)

    def _build_pet_controls(self):
        from piriview.core.display import PetColormap
        page = QWidget(); layout = QVBoxLayout(page); form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        layout.addLayout(form); layout.addStretch(1)
        scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setWidget(page)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.tabs.insertTab(1, scroll, 'Fused image'); self.forms['Fused image'] = form
        self.fusion = QComboBox(); self.fusion.setAccessibleName('3D fused image source')
        self.fusion.setMinimumContentsLength(8)
        self.fusion.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.fusion.addItem('No fused overlay', None)
        for f in self.data.available_fusions:
            self.fusion.addItem(f.name, f.fusion_id)
        self.fusion.currentIndexChanged.connect(self._fusion_changed); form.addRow('Fusion', self.fusion)
        self.pet_visible = QCheckBox('Show fused volume')
        self.pet_visible.toggled.connect(lambda value: self._change(pet_visible=value))
        form.addRow(self.pet_visible)
        self.pet_mode = QComboBox(); self.pet_mode.addItem('Composite', 'composite'); self.pet_mode.addItem('MIP (fused image only)', 'mip')
        self.pet_mode.currentIndexChanged.connect(lambda: self._change(pet_mode=self.pet_mode.currentData()))
        form.addRow('Render mode', self.pet_mode)
        self.pet_minimum = self._spin(-1e12, 1e12, '3D fused-image minimum', 3)
        self.pet_maximum = self._spin(-1e12, 1e12, '3D fused-image maximum', 3)
        for spin in (self.pet_minimum, self.pet_maximum):
            spin.editingFinished.connect(self._pet_range_changed)
        form.addRow('Minimum', self.pet_minimum); form.addRow('Maximum', self.pet_maximum)
        self.pet_colormap = QComboBox()
        for cmap in PetColormap:
            self.pet_colormap.addItem(cmap.value, cmap.value)
        self.pet_colormap.currentIndexChanged.connect(lambda: self._change(pet_colormap=self.pet_colormap.currentData()))
        form.addRow('Colormap', self.pet_colormap)
        self.pet_opacity = self._spin(0, 100, '3D fused-image opacity', 0); self.pet_opacity.setSuffix(' %')
        self.pet_opacity.valueChanged.connect(lambda value: self._change(pet_opacity=value/100))
        form.addRow('Opacity', self.pet_opacity)
        self.pet_plane = QCheckBox('Blend fused image on cut face')
        self.pet_plane.toggled.connect(lambda value: self._change(pet_plane=value)); form.addRow(self.pet_plane)
        self.pet_notice = QLabel(); self.pet_notice.setWordWrap(True); form.addRow(self.pet_notice)
        note = QLabel('CT and the fused image use Composite together. For a projection, hide the other volume. Dragging uses preview quality and refines on release.')
        note.setWordWrap(True); form.addRow(note)
        self.clip.setText('Clip all layers')
        self.clip.setToolTip('Cut CT, fused image, heatmap and selected surfaces with the same physical plane.')

    def _build_heatmap_controls(self):
        from piriview.core.display import PetColormap
        page = QWidget(); layout = QVBoxLayout(page); form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        layout.addLayout(form); layout.addStretch(1)
        scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setWidget(page)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.tabs.addTab(scroll, 'Heatmap'); self.forms['Heatmap'] = form
        self.heatmap_source = QComboBox(); self.heatmap_source.setAccessibleName('3D quantitative heatmap source')
        self.heatmap_source.addItem('Off — solid segment colors', None)
        for source in self.data.heatmap_sources:
            self.heatmap_source.addItem(source.name or source.source_id, source.source_id)
        self.heatmap_source.setMinimumContentsLength(8)
        self.heatmap_source.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.heatmap_source.setToolTip('Sample original scalar values inside segments selected in the Segments tab, using the reviewed physical mapping.')
        self.heatmap_source.currentIndexChanged.connect(self._heatmap_source_changed)
        form.addRow('Source', self.heatmap_source)
        self.heatmap_mode = QComboBox(); self.heatmap_mode.setAccessibleName('3D heatmap mode')
        for title, value in (('Surface', 'surface'), ('Volume', 'volume'), ('Surface + Volume', 'both')):
            self.heatmap_mode.addItem(title, value)
        self.heatmap_mode.currentIndexChanged.connect(lambda: self._change(heatmap_mode=self.heatmap_mode.currentData()))
        form.addRow('Display', self.heatmap_mode)
        self.heatmap_resolution = QComboBox()
        self.heatmap_resolution.setAccessibleName('Heatmap resolution')
        for title, key in (('Automatic', 'automatic'), ('Original resolution', 'original'),
                           ('Balanced resolution', 'balanced'), ('Low resolution', 'low')):
            self.heatmap_resolution.addItem(title, key)
        self.heatmap_resolution.currentIndexChanged.connect(
            lambda: self._change(heatmap_resolution=self.heatmap_resolution.currentData()))
        form.addRow('Heatmap resolution', self.heatmap_resolution)
        self.grid_info = QLabel()
        self.grid_info.setWordWrap(True)
        form.addRow(self.grid_info)
        self.heatmap_minimum = self._spin(-1e12, 1e12, '3D heatmap minimum', 3)
        self.heatmap_maximum = self._spin(-1e12, 1e12, '3D heatmap maximum', 3)
        for spin in (self.heatmap_minimum, self.heatmap_maximum):
            spin.editingFinished.connect(self._heatmap_range_changed)
        form.insertRow(2, 'Heatmap minimum', self.heatmap_minimum)
        form.insertRow(3, 'Heatmap maximum', self.heatmap_maximum)
        self.heatmap_colormap = QComboBox(); self.heatmap_colormap.setAccessibleName('3D heatmap colormap')
        for colormap in PetColormap:
            self.heatmap_colormap.addItem(colormap.value, colormap.value)
        self.heatmap_colormap.currentIndexChanged.connect(
            lambda: self._change(heatmap_colormap=self.heatmap_colormap.currentData()))
        form.insertRow(4, 'Heatmap colormap', self.heatmap_colormap)
        self.heatmap_legend = QCheckBox('Show quantitative legend')
        self.heatmap_legend.toggled.connect(lambda value: self._change(heatmap_legend=value))
        form.insertRow(5, self.heatmap_legend)
        self.heatmap_notice = QLabel(); self.heatmap_notice.setWordWrap(True)
        self.heatmap_opacity = self._spin(0, 100, '3D heatmap volume opacity', 0)
        self.heatmap_opacity.setSuffix(' %')
        self.heatmap_opacity.valueChanged.connect(lambda value: self._change(heatmap_opacity=value/100))
        form.addRow('Volume opacity', self.heatmap_opacity)
        self.heatmap_curve = QComboBox(); self.heatmap_curve.setAccessibleName('3D heatmap opacity curve')
        self.heatmap_curve.addItem('Linear ramp', 'linear'); self.heatmap_curve.addItem('Uniform', 'uniform')
        self.heatmap_curve.addItem('Custom', 'custom')
        self.heatmap_curve.setToolTip('Choose a preset, then drag or numerically edit points below. The horizontal axis follows the displayed heatmap range.')
        self.heatmap_curve.currentIndexChanged.connect(self._heatmap_curve_changed)
        form.addRow('Opacity curve', self.heatmap_curve)
        self.heatmap_curve_editor = OpacityCurveEditor()
        self.heatmap_curve_editor.curve_changed.connect(lambda points: self._change(
            heatmap_curve='custom', heatmap_opacity_points=tuple(points)))
        form.addRow(self.heatmap_curve_editor)
        form.addRow(self.heatmap_notice)

    def _build_animation_controls(self):
        page = QWidget(); layout = QVBoxLayout(page); form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        layout.addLayout(form); layout.addStretch(1)
        scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setWidget(page)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.tabs.addTab(scroll, 'Animation'); self.forms['Animation'] = form
        self.rotation = QPushButton('Start rotation'); self.rotation.setCheckable(True)
        set_button_icon(self.rotation, 'rotate')
        self.rotation.setAccessibleName('Start or pause 3D camera rotation')
        self.rotation.setToolTip('Rotate the camera continuously around the scene vertical axis')
        self.rotation.toggled.connect(self._rotation_toggled)
        form.addRow(self.rotation)
        self.rotation_direction = QComboBox()
        self.rotation_direction.addItem('Clockwise', -1); self.rotation_direction.addItem('Counterclockwise', 1)
        self.rotation_direction.setAccessibleName('3D rotation direction')
        self.rotation_speed = self._spin(1, 180, '3D rotation speed', 0)
        self.rotation_speed.setValue(30); self.rotation_speed.setSuffix(' °/s')
        self.rotation_speed.valueChanged.connect(self._rotation_settings)
        self.rotation_direction.currentIndexChanged.connect(self._rotation_settings)
        form.addRow('Direction', self.rotation_direction); form.addRow('Preview speed', self.rotation_speed)
        self.rotation_center_pick = QPushButton('Pick center in 3D'); self.rotation_center_pick.setCheckable(True)
        set_button_icon(self.rotation_center_pick, 'crosshair')
        self.rotation_center_pick.setAccessibleName('Pick 3D rotation center')
        self.rotation_center_pick.setToolTip('Arm one click on visible 3D geometry to set the camera and video orbit center')
        self.rotation_center_pick.toggled.connect(self.rotation_center_pick_requested)
        form.addRow(self.rotation_center_pick)
        self.rotation_center_plane = QPushButton('Use cut-plane center'); set_button_icon(self.rotation_center_plane, 'oblique')
        self.rotation_center_plane.setAccessibleName('Use cut-plane center for 3D rotation')
        self.rotation_center_plane.setToolTip('Set the current native or oblique cut-face center as the camera and video orbit center')
        self.rotation_center_plane.clicked.connect(lambda: self.rotation_center_plane_requested.emit())
        form.addRow(self.rotation_center_plane)
        self.rotation_center_reset = QPushButton('Reset to scene center'); set_button_icon(self.rotation_center_reset, 'reset')
        self.rotation_center_reset.setAccessibleName('Reset 3D rotation center')
        self.rotation_center_reset.setToolTip('Restore the initial fitted scene center and hide the picked-center marker')
        self.rotation_center_reset.clicked.connect(lambda: self.rotation_center_reset_requested.emit())
        form.addRow(self.rotation_center_reset)
        self.rotation_center_status = QLabel('Rotation center: scene center')
        self.rotation_center_status.setWordWrap(True); form.addRow(self.rotation_center_status)
        self.video_duration = self._spin(1, 120, '3D video duration', 1)
        self.video_duration.setValue(8); self.video_duration.setSuffix(' s')
        self.video_fps = self._spin(5, 60, '3D video frame rate', 0)
        self.video_fps.setValue(30); self.video_fps.setSuffix(' fps')
        self.video_resolution = QComboBox(); self.video_resolution.setAccessibleName('3D video resolution')
        for title, size in (('Current window', None), ('720p', (1280, 720)), ('1080p', (1920, 1080))):
            self.video_resolution.addItem(title, size)
        form.addRow('Duration', self.video_duration); form.addRow('Frame rate', self.video_fps)
        form.addRow('Resolution', self.video_resolution)
        self.export_video = QPushButton('Save rotation video'); set_button_icon(self.export_video, 'video')
        self.export_video.setAccessibleName('Save 3D rotation video')
        self.export_video.setToolTip('Render one complete, evenly spaced camera orbit to an MP4 file')
        self.export_video.clicked.connect(self._request_video)
        form.addRow(self.export_video)
        note = QLabel('Video export renders every frame and restores the current camera afterward. It may take longer than the selected duration.')
        note.setWordWrap(True); form.addRow(note)

    def bind_rotation_center(self, point, description='Picked center'):
        self.rotation_center_pick.setChecked(False)
        self.rotation_center_status.setText(
            f'{description}: {point[0]:.1f}, {point[1]:.1f}, {point[2]:.1f} mm')

    def rotation_center_pick_failed(self):
        self.rotation_center_status.setText('No visible 3D object was found there; pick again or cancel the tool.')

    def bind_scene(self, state):
        selected = self.data.with_state(state)
        self.bind(state, self.data.labels, bool(self.data.images),
                  (selected.window_center, selected.window_width))
        self._refreshing = True
        try:
            self.source.setCurrentIndex(next(i for i in range(self.source.count())
                if self.source.itemData(i) == (state.cut_mode, state.cut_dataset_id)))
            self.orientation.setCurrentIndex(self.orientation.findData(state.cut_orientation))
            shape = selected.image_values.shape if state.cut_mode == 'image' else self.data.mask_values.shape
            count = dict(zip(('axial', 'coronal', 'sagittal'), shape))[state.cut_orientation]
            self.position.setRange(0, count - 1); self.position.setValue(state.cut_index)
            self.position_label.setText(f'{state.cut_index + 1}/{count}')
            self.cut_visible.setChecked(state.cut_visible); self.oblique.setChecked(state.cut_oblique)
            self.tilt_horizontal.setValue(state.cut_tilt[0]); self.tilt_vertical.setValue(state.cut_tilt[1])
            self.offset.setValue(state.cut_offset)
            self.handles.setChecked(state.cut_handles)
            self.handles.setEnabled(state.clip_enabled or state.cut_visible)
            for widget in (self.tilt_horizontal, self.tilt_vertical, self.offset, self.reset_plane):
                widget.setEnabled(state.cut_oblique)
            for index in range(self.labels.count()):
                item = self.labels.item(index)
                item.setCheckState(Qt.CheckState.Checked if item.data(Qt.ItemDataRole.UserRole) in state.visible_labels
                                   else Qt.CheckState.Unchecked)
            self.source.model().item(0).setEnabled(state.segmentation_id is not None)
            self.cap.setEnabled(state.segmentation_id is not None)
            fusion = self.data.fusion_for_state(state)
            self.fusion.setCurrentIndex(self.fusion.findData(state.fusion_id))
            self.fusion.model().item(0).setEnabled(state.segmentation_id is not None)
            self.pet_visible.setChecked(state.pet_visible); self.pet_plane.setChecked(state.pet_plane)
            self.pet_minimum.setValue(state.pet_minimum); self.pet_maximum.setValue(state.pet_maximum)
            self.pet_colormap.setCurrentText(state.pet_colormap); self.pet_opacity.setValue(state.pet_opacity*100)
            self.pet_mode.setCurrentIndex(self.pet_mode.findData(state.pet_mode))
            for widget in (self.pet_visible, self.pet_plane, self.pet_minimum, self.pet_maximum,
                           self.pet_colormap, self.pet_opacity, self.pet_mode):
                widget.setEnabled(fusion is not None)
            self.volume_mode.setEnabled(bool(self.data.images) and not state.pet_visible and not state.heatmap_volume_enabled)
            self.pet_mode.setEnabled(fusion is not None and not state.volume_visible and not state.heatmap_volume_enabled)
            self.crop_enabled.setText('Crop CT and heatmap volumes' if state.heatmap_volume_enabled else 'Crop CT volume only')
            self.pet_notice.setText(
                f'{fusion.overlay.name} · {fusion.units}' if fusion else
                'Create a reviewed fused image in the main viewer to add an overlay here.')
            heatmap = self.data.heatmap_for_state(state)
            self.heatmap_source.setCurrentIndex(self.heatmap_source.findData(state.heatmap_source_id))
            self.heatmap_minimum.setValue(state.heatmap_minimum)
            self.heatmap_maximum.setValue(state.heatmap_maximum)
            self.heatmap_colormap.setCurrentText(state.heatmap_colormap)
            self.heatmap_legend.setChecked(state.heatmap_legend)
            self.heatmap_resolution.setCurrentIndex(self.heatmap_resolution.findData(state.heatmap_resolution))
            self.heatmap_resolution.setEnabled(state.heatmap_volume_enabled)
            self.grid_info.setVisible(state.heatmap_volume_enabled)
            self.heatmap_mode.setCurrentIndex(self.heatmap_mode.findData(state.heatmap_mode))
            self.heatmap_opacity.setValue(state.heatmap_opacity*100)
            self.heatmap_curve.setCurrentIndex(self.heatmap_curve.findData(state.heatmap_curve))
            self.heatmap_curve_editor.set_curve(state.heatmap_opacity_points,
                                                state.heatmap_minimum, state.heatmap_maximum)
            self.heatmap_opacity.setEnabled(state.heatmap_volume_enabled)
            self.heatmap_curve.setEnabled(state.heatmap_volume_enabled)
            self.heatmap_curve_editor.setEnabled(state.heatmap_volume_enabled)
            enabled = heatmap is not None
            self.heatmap_source.setEnabled(bool(self.data.labels and self.data.heatmap_sources))
            for widget in (self.heatmap_minimum, self.heatmap_maximum,
                           self.heatmap_colormap, self.heatmap_legend, self.heatmap_mode):
                widget.setEnabled(enabled)
            self.heatmap_notice.setText(
                (f'Units: {heatmap.units}. Missing coverage: gray surface, transparent volume. '
                 'Display samples in source units. '
                 'CT crop and cut plane apply. Lower surface opacity to see inside combined mode.' if heatmap else
                 'Choose a reviewed scalar source. Select segments in the Segments tab.'))
        finally:
            self._refreshing = False

    def show_grid(self, grid):
        from numpy.linalg import norm
        if grid is None:
            self.grid_info.clear()
            return
        dims = ' × '.join(str(n) for n in grid.values.shape[::-1])
        spacing = ' × '.join(f'{v:.3g}' for v in norm(grid.affine[:3,:3], axis=0))
        mode = 'Native' if grid.factor == 1 else f'Reduced {grid.factor}× per axis, peak per occupied block'
        self.grid_info.setText(f'{mode}. Texture {dims} (XYZ), spacing {spacing} mm.')

    def _change(self, **changes):
        source = changes.get('heatmap_source_id', self._state.heatmap_source_id)
        mode = changes.get('heatmap_mode', self._state.heatmap_mode)
        if source is not None and mode in ('volume', 'both'):
            changes.update(volume_mode='composite', pet_mode='composite')
        if changes.get('pet_visible') and self._state.volume_visible or changes.get('volume_visible') and self._state.pet_visible:
            changes.update(volume_mode='composite', pet_mode='composite')
        super()._change(**changes)

    def _fusion_changed(self):
        if self._refreshing:
            return
        identity = self.fusion.currentData()
        if identity is None:
            self._change(fusion_id=None, pet_visible=False); return
        fusion = next(f for f in self.data.available_fusions if f.fusion_id == identity)
        source = next(s for s in self.data.images if s.dataset_id == fusion.base_id)
        count = dict(zip(('axial','coronal','sagittal'), source.values.shape))[self._state.cut_orientation]
        changes = dict(fusion_id=identity, pet_visible=True, pet_minimum=fusion.minimum,
            pet_maximum=fusion.maximum, pet_colormap=fusion.colormap, pet_mode='composite', volume_mode='composite',
            cut_mode='image', cut_dataset_id=fusion.base_id, cut_index=min(self._state.cut_index, count-1))
        if fusion.base_id != self._state.cut_dataset_id:
            changes.update(crop_enabled=False, crop_bounds=FULL_CROP, cut_oblique=False, cut_tilt=(0.,0.), cut_offset=0.)
        self._change(**changes)

    def _pet_range_changed(self):
        if self.pet_minimum.value() < self.pet_maximum.value():
            self._change(pet_minimum=self.pet_minimum.value(), pet_maximum=self.pet_maximum.value())
        else:
            self.bind_scene(self._state)

    def _heatmap_source_changed(self):
        if self._refreshing:
            return
        identity = self.heatmap_source.currentData()
        if identity is None:
            self._change(heatmap_source_id=None); return
        source = next(item for item in self.data.heatmap_sources if item.source_id == identity)
        self._change(heatmap_source_id=identity, heatmap_minimum=source.minimum,
                     heatmap_maximum=source.maximum, heatmap_colormap=source.colormap)

    def _heatmap_range_changed(self):
        if self._refreshing:
            return
        if self.heatmap_minimum.value() < self.heatmap_maximum.value():
            self._change(heatmap_minimum=self.heatmap_minimum.value(),
                         heatmap_maximum=self.heatmap_maximum.value())
        else:
            self.bind_scene(self._state)

    def _heatmap_curve_changed(self):
        if self._refreshing:
            return
        curve = self.heatmap_curve.currentData()
        points = (((0., 1.), (1., 1.)) if curve == 'uniform' else
                  ((0., 0.), (1., 1.)) if curve == 'linear' else
                  self._state.heatmap_opacity_points)
        self._change(heatmap_curve=curve, heatmap_opacity_points=points)

    def _rotation_toggled(self, active):
        self.rotation.setText('Pause rotation' if active else 'Start rotation')
        self.rotation_toggled.emit(bool(active))

    def _rotation_settings(self):
        if not self._refreshing:
            self.rotation_settings_changed.emit(float(self.rotation_speed.value()),
                                                int(self.rotation_direction.currentData()))

    def _request_video(self):
        self.video_requested.emit(dict(duration=float(self.video_duration.value()),
            fps=int(self.video_fps.value()), direction=int(self.rotation_direction.currentData()),
            size=self.video_resolution.currentData()))

    def _source_changed(self):
        if not self._refreshing:
            mode, identity = self.source.currentData()
            shape = (next(image.values.shape for image in self.data.images if image.dataset_id == identity)
                     if mode == 'image' else self.data.mask_values.shape)
            count = dict(zip(('axial', 'coronal', 'sagittal'), shape))[self._state.cut_orientation]
            self._change(cut_mode=mode, cut_dataset_id=identity, cut_index=min(self._state.cut_index, count-1),
                         cut_oblique=False, cut_tilt=(0., 0.), cut_offset=0.,
                         crop_enabled=False, crop_bounds=FULL_CROP, fusion_id=None, pet_visible=False)

    def _orientation_changed(self):
        if not self._refreshing:
            state = self._state
            shape = self.data.with_state(state).image_values.shape if state.cut_mode == 'image' else self.data.mask_values.shape
            orientation = self.orientation.currentData()
            count = dict(zip(('axial', 'coronal', 'sagittal'), shape))[orientation]
            self._change(cut_orientation=orientation, cut_index=min(state.cut_index, count-1),
                         cut_tilt=(0., 0.), cut_offset=0.)

    def _tilt_changed(self):
        self._change(cut_tilt=(self.tilt_horizontal.value(), self.tilt_vertical.value()))

    def _labels_changed(self):
        self._change(visible_labels=tuple(self.labels.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(self.labels.count()) if self.labels.item(i).checkState() == Qt.CheckState.Checked))
