"""Lung volume selection and masking intentions; existing services own all data."""
from PySide6.QtCore import QSignalBlocker, QTimer
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QFormLayout, QGroupBox,
    QLabel, QPushButton, QRadioButton, QVBoxLayout, QScrollArea, QWidget, QFrame, QTabWidget)

from piriview.fusion.models import FusionSeriesDescriptor
from piriview.ui.icons import set_button_icon


class LungPerfusionWorkspace:
    def create_tools(self, context, parent):
        self.context = context
        self.active = False
        self.panel = QGroupBox('Lung Perfusion', parent)
        layout = QVBoxLayout(self.panel)
        from piriview.ui.vascular.section import ToolSection, ToolAccordion
        self.sections_scroll = scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setMinimumHeight(90)
        contents = QWidget()
        sections_layout = QVBoxLayout(contents)
        sections_layout.setContentsMargins(0, 0, 0, 0)
        scroll.setWidget(contents)
        layout.addWidget(scroll, 1)
        volume = ToolSection('Volume Selection', sections_layout)
        form = QFormLayout()
        volume.content.addLayout(form)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        self.separate = QRadioButton('Separate volumes')
        self.existing = QRadioButton('Existing Fusion series')
        self.modes = QButtonGroup(self.panel)
        self.modes.addButton(self.separate)
        self.modes.addButton(self.existing)
        self.separate.setChecked(True)
        self.background, self.overlay, self.fusion = QComboBox(), QComboBox(), QComboBox()
        for combo, name in ((self.background, 'Background'), (self.overlay, 'Overlay'),
                            (self.fusion, 'Existing Fusion series')):
            combo.setAccessibleName(name)
            combo.setToolTip(name)
            combo.setMinimumContentsLength(12)
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        form.addRow(self.separate)
        form.addRow('Background', self.background)
        form.addRow('Overlay', self.overlay)
        form.addRow(self.existing)
        form.addRow('Fusion series', self.fusion)
        self.load = QPushButton('Load Volumes')
        self.load.setAccessibleName('Load Volumes')
        self.load.setToolTip('Review the selected pair in Fusion, or load an existing Fusion and its sources.')
        set_button_icon(self.load, 'open')
        form.addRow(self.load)
        self.status = QLabel('Select sources, then click Load Volumes.')
        self.status.setWordWrap(True)
        form.addRow(self.status)
        masking = ToolSection('Masking', sections_layout)
        masking_layout = masking.content
        self.mask = QPushButton('Mask Volumes…')
        self.mask.setToolTip('Mask the loaded Fusion and both numerical source volumes using an existing segmentation.')
        set_button_icon(self.mask, 'segment')
        self.mask.clicked.connect(self._mask)
        masking_layout.addWidget(self.mask)
        from .lung_segmentation import LungSegmentation
        self.segmentation = LungSegmentation(context,self.panel)
        self.segmentation.setTitle('')
        self.segmentation.setFlat(True)
        segmentation_section = ToolSection('Segmentation', sections_layout)
        self.segmentation_tabs=QTabWidget()
        self.segmentation_tabs.addTab(self.segmentation,'Threshold')
        planned=QLabel('AI inference — planned. Future perfusion-defect AI models will be available here.')
        planned.setWordWrap(True)
        self.segmentation_tabs.addTab(planned,'AI Inference')
        self.segmentation_tabs.currentChanged.connect(lambda index:self.segmentation.suspend_preview(index!=0))
        segmentation_section.content.addWidget(self.segmentation_tabs)
        post_section=ToolSection('Postprocessing',sections_layout)
        quick_section=ToolSection('Quick Perfusion Defect',sections_layout)
        sections_layout.addStretch()
        self.accordion = ToolAccordion(contents, (volume, masking, segmentation_section, post_section, quick_section),
                                       default_section=volume, reset_on_show=False)
        from .lung_results import LungResults
        self.results = LungResults(context, self.panel)
        layout.addWidget(self.results)
        from .lung_postprocessing import LungPostprocessing
        self.postprocessing=LungPostprocessing(context,self.results,self.panel)
        post_section.content.addWidget(self.postprocessing)
        from .lung_quick import LungQuickPerfusion
        self.quick=LungQuickPerfusion(context,self.results,quick_section,self.panel)
        quick_section.content.addWidget(self.quick)
        quick_section.toggle.toggled.connect(lambda opened: QTimer.singleShot(0, self.quick,
            lambda: scroll.ensureWidgetVisible(self.quick, 0, 0)) if opened else None)
        self.separate.toggled.connect(self._mode_changed)
        self.load.clicked.connect(self._load)
        context.controller.subscribe(self._event)
        controller, listener = context.controller, self._event
        self.panel.destroyed.connect(lambda: controller.unsubscribe(listener))
        self.refresh()
        return self.panel

    def _mode_changed(self):
        separate = self.separate.isChecked()
        self.background.setEnabled(separate)
        self.overlay.setEnabled(separate)
        self.fusion.setEnabled(not separate)

    def refresh(self):
        catalog = self.context.controller.series_catalog()
        for combo, predicate in (
            (self.background, lambda d: not isinstance(d, FusionSeriesDescriptor) and d.modality.strip().upper() == 'CT'),
            (self.overlay, lambda d: not isinstance(d, FusionSeriesDescriptor) and d.modality.strip().upper() not in ('FUSION', 'SEG', 'RTSTRUCT', 'RGB')),
            (self.fusion, lambda d: isinstance(d, FusionSeriesDescriptor)),
        ):
            identity = combo.currentData()
            with QSignalBlocker(combo):
                combo.clear()
                combo.addItem('Select…', None)
                for descriptor in catalog:
                    if predicate(descriptor):
                        combo.addItem(f'{descriptor.series_number or ""} · {descriptor.description or descriptor.modality}', descriptor.dataset_id)
                combo.setCurrentIndex(max(0, combo.findData(identity)))
        self._mode_changed()
        self._refresh_mask()

    def _refresh_mask(self):
        self.mask.setEnabled(self.context.current_lung_fusion() is not None)

    def _restore_loaded_selection(self):
        """Display the restored exact Nav2 triplet without running Load Volumes."""
        identity = self.context.current_lung_fusion()
        if identity is None:
            return
        fusion = self.context.controller.imaging.fusion_descriptor(identity)
        for combo, value in ((self.fusion, identity), (self.background, fusion.base_dataset_id),
                             (self.overlay, fusion.overlay_dataset_id)):
            with QSignalBlocker(combo):
                combo.setCurrentIndex(max(0, combo.findData(value)))
        self.existing.setChecked(True)
        self.status.setText('Loaded: Fusion, Background and Overlay.')

    def _mask(self):
        try:
            self.context.mask_lung_volumes()
        except (ValueError, KeyError, OSError, RuntimeError) as error:
            self.status.setText(f'Could not mask volumes: {error}')

    def _event(self, event):
        if event.topic in ('datasets_changed','workspace_imported','project_loaded','fusion_changed',
                           'segments_changed','presentation_changed','series_assigned','coordinate_links_changed'):
            self.segmentation.refresh()
            self.results.refresh()
            self.quick.refresh()
            self.postprocessing.refresh()
        if event.topic in ('navigation_changed','active_cell_changed','visible_cells_changed',
                           'crosshair_changed','presentation_changed','series_assigned'):
            self.segmentation.navigation_changed()
            self.postprocessing.refresh()
        if event.topic in ('datasets_changed', 'workspace_imported', 'project_loaded', 'fusion_changed'):
            self.refresh()
            if event.topic == 'project_loaded':
                self._restore_loaded_selection()
        elif event.topic in ('presentation_changed', 'series_assigned'):
            self._refresh_mask()

    def _load(self):
        try:
            if self.separate.isChecked():
                result = self.context.review_fusion_pair(self.background.currentData(), self.overlay.currentData())
                if result is None:
                    return
                identity = result.dataset_id
            else:
                identity = self.fusion.currentData()
            self.context.load_lung_fusion(identity)
            self.status.setText('Loaded: Fusion, Background and Overlay.')
        except (ValueError, KeyError, OSError, RuntimeError) as error:
            self.status.setText(f'Could not load volumes: {error}')

    def activate(self):
        self.context.lung_presentation(True)
        self.active = True
        self.refresh()
        self._restore_loaded_selection()
        self.accordion.reset()
        self.sections_scroll.verticalScrollBar().setValue(0)
        self.segmentation.activate()
        self.results.activate()
        self.quick.activate()
        self.postprocessing.active=True;self.postprocessing.reload()

    def deactivate(self):
        if getattr(self, 'active', False):
            self.postprocessing.active=False
            self.segmentation.deactivate()
            self.results.deactivate()
            self.quick.deactivate()
            self.context.lung_presentation(False)
            self.active = False

    def palette_changed(self,key):
        self.results.set_contextual(key=='workspace')

    def shutdown(self):
        self.results.deactivate(notify=False)
        self.segmentation.shutdown()
        self.quick.shutdown()
        self.context.controller.unsubscribe(self._event)
