"""Reference prediction presentation. Original images and jobs retain their owners."""
import json
from dataclasses import replace

from PySide6.QtCore import Qt, QTimer, QThread, QSignalBlocker
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout,
                               QLabel, QMessageBox, QPlainTextEdit, QPushButton, QSlider,
                               QSpinBox, QVBoxLayout, QWidget, QScrollArea, QProgressBar)

from piriview.ai.registry import RegistryError
from piriview.ai.runtime import RuntimeError
from piriview.ai.runtime.prediction import PredictionInput
from piriview.ai.runtime.qualification import review_model
from piriview.ai.runtime.service import ACTIVE
from piriview.core.provenance import Attribution
from piriview.ai.runtime.workflow import review_workflow
from piriview.ai.workflows import WorkflowError
from piriview.ui.background import run_import_task
from piriview.ui.icons import set_button_icon


class _ReviewTask(QThread):
    """Bounded metadata/artifact reading only; model execution stays runtime-owned."""
    def __init__(self, operation, parent):
        super().__init__(parent)
        self.operation = operation
        self.result = self.error = None

    def run(self):
        try:
            self.result = self.operation()
        except Exception as error:
            self.error = error


class AIPredictionDialog(QDialog):
    def __init__(self, service, registry, install_id, imaging, parent=None, *, controller=None, workflow_registry=None, workflow_reference=None, guided=False, initial_source_id=None, initial_device="cpu", initial_choice=None):
        super().__init__(parent)
        self.service, self.registry, self.install_id, self.imaging = service, registry, install_id, imaging
        self.controller = controller
        self.workflow_registry, self.workflow_reference = workflow_registry, workflow_reference
        self.guided = guided
        self._check_task = None
        self._check_serial = 0
        self._closing = None
        self._closed = False
        self._accepted = False
        self._failure = None
        self.auto_check = QTimer(self)
        self.auto_check.setSingleShot(True)
        self.auto_check.setInterval(250)
        self.auto_check.timeout.connect(self.prepare)
        self._reviewed_outputs = set()
        self._outputs_job = None
        self.review = self.engine = self.source = self.job_id = None
        self._shown_job = None
        self.setWindowTitle('AI Segmentation' if guided else 'Component test — review results')
        self.resize(880, 480 if guided else 780)
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        layout = QVBoxLayout(body)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        note = QLabel('Choose an original CT and a saved model or workflow. Run, inspect each result, then accept new segmentations.' if guided else 'Test one model component. Review results before accepting new segmentations.')
        note.setWordWrap(True)
        layout.addWidget(note)
        form = self.input_form = QFormLayout()
        self.component = QComboBox()
        self._dimensions = {}
        if guided:
            from piriview.ui.ai_choices import segmentation_choices
            self.choices = segmentation_choices(registry, workflow_registry)
            for choice in self.choices:
                self.component.addItem(choice.title, choice.component_id)
            index = next((i for i, c in enumerate(self.choices) if c == initial_choice), None)
            if index is None:
                index = next((i for i, c in enumerate(self.choices) if c.workflow_reference == workflow_reference and workflow_reference is not None), None)
            if index is None:
                index = next((i for i, c in enumerate(self.choices) if c.install_id == install_id), 0)
            self.component.setCurrentIndex(index)
        elif workflow_reference:
            workflow = workflow_registry.load(*workflow_reference)
            self.component.addItem(workflow.display_name, None)
        else:
            for component in registry.load_record(install_id).components:
                self.component.addItem(component.component_id, component.component_id)
                self._dimensions[component.component_id] = component.inputs[0].spatial_dimensions == 2
        self.input = QComboBox()
        for descriptor in imaging.series():
            try:
                imaging.acquire_quantitative_snapshot(descriptor.dataset_id, imaging.catalog_revision)
            except ValueError:
                continue
            self.input.addItem(descriptor.description or descriptor.dataset_id, descriptor.dataset_id)
        if initial_source_id is not None:
            self.input.setCurrentIndex(self.input.findData(initial_source_id))
        self.slice = QSpinBox()
        self.slice.setMinimum(1)
        self.slice_field = QComboBox()
        self.slice_field.setAccessibleName('PiriView slice metadata Text field')
        self.device = QComboBox()
        self.device.addItem('CPU', 'cpu')
        for i in range(16):
            self.device.addItem(f'NVIDIA CUDA device {i}', f'cuda:{i}')
        self.device.setCurrentIndex(max(0, self.device.findData(initial_device)))
        for title, control in [('Model / workflow' if guided else 'Workflow' if workflow_reference else 'Component', self.component), ('Original source', self.input),
                               ('Native axial slice (1-based; 2D only)', self.slice),
                               ('Slice metadata Text field', self.slice_field), ('Compute device', self.device)]:
            control.setAccessibleName(title)
            form.addRow(title, control)
        layout.addLayout(form)
        self.workflow_summary = QLabel()
        self.workflow_summary.setWordWrap(True)
        self.workflow_summary.setTextFormat(Qt.TextFormat.PlainText)
        self.workflow_summary.setVisible(bool(workflow_reference))
        layout.addWidget(self.workflow_summary)
        self.readiness = QLabel()
        self.readiness.setWordWrap(True)
        self.readiness.setTextFormat(Qt.TextFormat.PlainText)
        self.readiness.setAccessibleName('AI segmentation readiness')
        self.readiness.setVisible(guided)
        layout.addWidget(self.readiness)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setAccessibleName('AI segmentation progress')
        self.progress.hide()
        layout.addWidget(self.progress)
        self.consent = QCheckBox('I confirm this CT is suitable and trust the selected model files for this run.')
        self.consent.setAccessibleName('Confirm input suitability and exact model trust')
        self.consent.setToolTip('Applies to this reviewed input, exact model files, engine and device. Changing a choice resets confirmation.')
        self.consent.setVisible(guided)
        layout.addWidget(self.consent)
        self.confirm = QCheckBox('I confirm this original image is CT in HU and is compatible with this model’s expected input.')
        self.confirm.setToolTip('An explicit test-only assertion for undocumented units; this does not rewrite source or package metadata.')
        layout.addWidget(self.confirm)
        self.trust = QCheckBox('I trust the exact reviewed model files and their source.')
        self.trust.setToolTip('Checkpoint loading can execute code. Process ownership is not a security sandbox.')
        layout.addWidget(self.trust)
        self.confirm.setVisible(not guided)
        self.trust.setVisible(not guided)
        self.scientific_warning = QLabel('')
        self.scientific_warning.setWordWrap(True)
        self.scientific_warning.hide()
        layout.addWidget(self.scientific_warning)
        self.scientific_ack = QCheckBox('I acknowledge the workflow warning and its experimental use.')
        self.scientific_ack.hide()
        self.scientific_ack.toggled.connect(self.refresh)
        layout.addWidget(self.scientific_ack)
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setMaximumHeight(190)
        self.report.setAccessibleName('Prediction review and job result')
        self.advanced_toggle = self.button('Advanced / Technical details', 'preferences', lambda: None)
        self.advanced_toggle.setCheckable(True)
        self.advanced = QWidget()
        advanced_layout = QVBoxLayout(self.advanced)
        self.engine_details = QLabel()
        self.engine_details.setWordWrap(True)
        self.engine_details.setTextFormat(Qt.TextFormat.PlainText)
        advanced_layout.addWidget(self.engine_details)
        advanced_layout.addWidget(self.report)
        self.setup_button = self.button('AI engine setup…', 'preferences', self.setup_engine)
        self.manage_button = self.button('Manage models and workflows…', 'preferences', self.manage_models)
        self.retry_button = self.button('Check again', 'check', self.invalidate)
        advanced_layout.addWidget(self.retry_button)
        advanced_layout.addWidget(self.setup_button)
        advanced_layout.addWidget(self.manage_button)
        layout.addWidget(self.advanced_toggle)
        layout.addWidget(self.advanced)
        self.advanced.setVisible(not guided)
        self.advanced_toggle.setVisible(guided)
        self.advanced_toggle.toggled.connect(self.advanced.setVisible)
        self.fix_button = self.button('Resolve setup…', 'preferences', self.resolve_setup)
        self.fix_button.hide()
        layout.addWidget(self.fix_button)
        self.output = QComboBox()
        self.output.setAccessibleName('Prediction output to review')
        self.output.currentIndexChanged.connect(self.output_changed)
        layout.addWidget(self.output)
        self.output_reviewed = QCheckBox('I have inspected this output and its coverage for acceptance.')
        self.output_reviewed.toggled.connect(self.mark_output_reviewed)
        layout.addWidget(self.output_reviewed)
        self.accept_button = self.button('Accept reviewed outputs as new segmentations', 'check', self.accept_outputs)
        layout.addWidget(self.accept_button)
        if guided:
            self.accept_button.setText("Accept segmentations")
        self.preview = QLabel('No prediction yet')
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(280, 180)
        self.preview.setAccessibleName('Temporary original axial prediction overlay')
        layout.addWidget(self.preview, 1)
        self.preview_slice = QSlider(Qt.Orientation.Horizontal)
        self.preview_slice.setAccessibleName('Temporary preview native slice')
        self.preview_slice.valueChanged.connect(self.draw_preview)
        self.preview_slice.setEnabled(False)
        layout.addWidget(self.preview_slice)
        self.legend = QLabel('Preview uses original axial array order; no live viewer navigation or segmentation changes.')
        self.legend.setWordWrap(True)
        layout.addWidget(self.legend)
        self.empty_space = QWidget()
        layout.addWidget(self.empty_space, 1)
        row = QHBoxLayout()
        self.review_button = self.button('Review input and model', 'check', self.prepare)
        self.start_button = self.button('Run segmentation' if guided else 'Test component', 'ai', self.start)
        self.cancel_button = self.button('Cancel / discard', 'close', self.discard)
        for button in (self.review_button, self.start_button, self.cancel_button):
            row.addWidget(button)
        row.addStretch()
        row.addWidget(self.button('Close', 'close', self.accept))
        outer.addLayout(row)
        self.review_button.setVisible(not guided)
        for control in (self.component, self.input, self.device):
            control.currentIndexChanged.connect(self.invalidate)
        self.slice.valueChanged.connect(self.invalidate)
        self.slice_field.currentIndexChanged.connect(self.invalidate)
        self.consent.toggled.connect(self._confirm_run)
        self.confirm.toggled.connect(self.refresh)
        self.trust.toggled.connect(self.refresh)
        self.timer = QTimer(self)
        self.timer.setInterval(300)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        self.invalidate()

    def button(self, text, icon, callback):
        button = QPushButton(text)
        set_button_icon(button, icon)
        button.setAccessibleName(text)
        button.setToolTip(text)
        button.clicked.connect(callback)
        return button

    def selected_choice(self):
        if self.guided and 0 <= self.component.currentIndex() < len(self.choices):
            return self.choices[self.component.currentIndex()]
        return None

    def _confirm_run(self, checked):
        self.confirm.setChecked(checked)
        self.trust.setChecked(checked)
        self.refresh()

    def _describe_selection(self):
        if self.guided:
            choice = self.selected_choice()
            self.workflow_reference = choice.workflow_reference if choice else None
            self.install_id = choice.install_id if choice else None
            self._dimensions = {choice.component_id: choice.two_d} if choice else {}
        if self.workflow_reference:
            workflow = self.workflow_registry.load(*self.workflow_reference)
            count = sum(n.operation == 'model.infer' for n in workflow.nodes)
            levels = []
            for node in workflow.nodes:
                if node.operation == 'geometry.select_label_slice':
                    value = node.parameters.get('target_label', '')
                    levels.append(str(workflow.parameters[value[1:]].value if isinstance(value, str) and value.startswith('$') else value))
            description = f'Runs all {count} model stages automatically.'
            if levels:
                description += ' Selected level: ' + ', '.join(levels) + '.'
        else:
            description = ('Segments one selected axial slice.' if self._dimensions.get(self.component.currentData())
                           else 'Segments the whole original CT volume.')
        self.workflow_summary.setText(description)
        self.workflow_summary.show()
        component = self._chosen_component()
        selected_slices = component is not None and component.adapter.settings.get('representation_mode') == 'selected_slices'
        self.input_form.setRowVisible(self.slice, not self.workflow_reference and self._dimensions.get(self.component.currentData(), False) and not selected_slices)
        self.input_form.setRowVisible(self.slice_field, selected_slices)
        with QSignalBlocker(self.slice_field):
            old = self.slice_field.currentData()
            self.slice_field.clear()
            if selected_slices and self.controller is not None and self.controller.batch.store is not None:
                store = self.controller.batch.store
                matches = [case for case in store.catalogue.cases
                           if any(binding.dataset_id == self.input.currentData() for binding in case.bindings)]
                if len(matches) == 1:
                    case = matches[0]
                    for field in store.catalogue.definition.case_fields:
                        if field.kind == 'text':
                            value = next((v.value for v in case.current.fields if v.field_id == field.field_id), None)
                            if value:
                                self.slice_field.addItem(field.name, field.field_id)
            self.slice_field.setCurrentIndex(max(0, self.slice_field.findData(old)))
        if selected_slices:
            self.workflow_summary.setText('Selected-slice 2D: bind one Text field from the source Batch case. The model returns one slice segmentation.')

    def _chosen_component(self):
        if self.workflow_reference:
            return None
        install_id = self.selected_choice().install_id if self.guided and self.selected_choice() else self.install_id
        if install_id is None:
            return None
        return next((c for c in self.registry.load_record(install_id).components
                     if c.component_id == self.component.currentData()), None)

    def invalidate(self, *_):
        self.auto_check.stop()
        self._check_serial += 1
        self._accepted = False
        self._failure = None
        if self.job_id:
            self.service.discard_prediction(self.job_id)
        self.review = self.engine = self.source = self.job_id = None
        self._shown_job = None
        self._outputs_job = None
        self._reviewed_outputs.clear()
        self.output.clear()
        self.output_reviewed.setChecked(False)
        self.consent.setChecked(False)
        self.trust.setChecked(False)
        self.confirm.setChecked(False)
        self.scientific_ack.setChecked(False)
        self.scientific_warning.hide()
        self.scientific_ack.hide()
        self.preview.clear()
        self.preview.setText('No prediction yet')
        self.preview_slice.setEnabled(False)
        self.slice.blockSignals(True)
        try:
            snapshot = self.imaging.acquire_quantitative_snapshot(self.input.currentData(), self.imaging.catalog_revision)
            self.slice.setMaximum(snapshot.values.shape[0])
        except ValueError:
            pass
        self.slice.blockSignals(False)
        self.report.setPlainText('Select an original source and component, then review.\nLimits: 30 minutes, 16 GiB worker memory, 1 GiB stored and float32 source, subject to plan and available RAM.\nCUDA computes on the selected GPU; output accumulation uses CPU memory.\nReview each result before accepting it as a new segmentation. Save the project to retain accepted results.')
        try:
            self._describe_selection()
        except (ValueError, OSError, RegistryError, WorkflowError) as error:
            self._failure = str(error)
        if self.guided and not self._closed and not self._failure:
            self.auto_check.start()
        self.refresh()

    def prepare(self):
        self.auto_check.stop()
        if self._closed or self._check_task is not None:
            return
        self._failure = None
        try:
            if self.guided and self.selected_choice() is None:
                raise ValueError('Choose or import a model or saved workflow. Multistage packages need a configured workflow.')
            epoch = self.service.prediction_epoch
            snapshot = self.imaging.acquire_quantitative_snapshot(self.input.currentData(), self.imaging.catalog_revision)
            component_id, install_id = self.component.currentData(), self.install_id
            reference = self.workflow_reference
            slice_index = self.slice.value() - 1
            selected_field_id = self.slice_field.currentData()
            source_binding = None
            if self.controller is not None and self.controller.batch.store is not None:
                store = self.controller.batch.store
                matches = [(case, binding) for case in store.catalogue.cases
                           for binding in case.bindings if binding.dataset_id == self.input.currentData()]
                if len(matches) == 1:
                    case, binding = matches[0]
                    metadata_value = next((v.value for v in case.current.fields if v.field_id == selected_field_id), None)
                    source_binding = (case.case_id, binding.channel_id, binding.content_id,
                                      metadata_value)
            engine = self.service.configuration()
            if engine is None:
                raise ValueError('Set up the AI engine to continue. Choose its Python executable and confirm interpreter trust.')
            def check():
                selected_index = slice_index
                review = (review_workflow(self.workflow_registry, *reference) if reference
                          else review_model(self.registry, install_id, component_id))
                two_d = not reference and review.description['component']['inputs'][0]['spatial_dimensions'] == 2
                metadata = field_id = None
                selected_case = selected_image = selected_sha = None
                if two_d and review.description['component']['adapter'].get('representation_mode') == 'selected_slices':
                    field_id = selected_field_id
                    if field_id is None or source_binding is None:
                        raise ValueError('Open a Batch case with a populated slice-metadata Text field and bind it here.')
                    case_id, image_id, image_sha, metadata = source_binding
                    selected_case, selected_image = case_id, image_id
                    selected_sha = image_sha
                    from piriview.ai.training.selected_slices import parse_slice
                    item = parse_slice(metadata, case_id=case_id, field_id=field_id,
                        image_id=image_id, source_sha256=image_sha,
                        shape=snapshot.values.shape, affine=snapshot.affine)
                    if item.axis != 'axial':
                        raise ValueError('This selected-slice model supports axial source slices only.')
                    selected_index = item.index
                source = PredictionInput(snapshot, epoch, selected_index if two_d else None,
                                         True, field_id, metadata, selected_case, selected_image, selected_sha)
                if reference:
                    for _, model in review.models:
                        component = model.description['component']
                        replace(source, slice_index=0 if component['inputs'][0]['spatial_dimensions'] == 2 else None).validate(component)
                else:
                    source.validate(review.description['component'])
                return review, source, engine
            if self.guided:
                task = self._check_task = _ReviewTask(check, self)
                serial = self._check_serial
                task.finished.connect(lambda: self._checked(task, serial))
                task.start()
            else:
                self._apply_review(run_import_task(self, 'Verifying exact model files…', check, title='Review prediction'))
        except (ValueError, OSError, RuntimeError, RegistryError, WorkflowError) as error:
            self._prepare_failed(error)
        self.refresh()

    def _checked(self, task, serial):
        self._check_task = None
        result, error = task.result, task.error
        task.deleteLater()
        if self._closing is not None:
            self.done(self._closing)
            return
        if serial != self._check_serial:
            if not self._closed:
                self.auto_check.start()
            return
        try:
            if error is not None:
                raise error
            self._apply_review(result)
        except Exception as error:
            self._prepare_failed(error)
        self.refresh()

    def _apply_review(self, result):
        review, source, engine = result
        snapshot = source.snapshot
        if (source.epoch != self.service.prediction_epoch or snapshot.revision != self.imaging.catalog_revision
                or engine != self.service.configuration()):
            raise ValueError('The source workspace or AI engine changed during checks. Check again.')
        current = self.imaging.acquire_quantitative_snapshot(snapshot.owner_id, snapshot.revision)
        if current.owner_key != snapshot.owner_key:
            raise ValueError('The original CT changed during checks. Check again.')
        self.review, self.source, self.engine = review, source, engine
        warning = review.description['workflow']['policies'].get('scientific_warning', '') if self.workflow_reference else ''
        self.scientific_warning.setText(str(warning))
        self.scientific_warning.setTextFormat(Qt.TextFormat.PlainText)
        self.scientific_warning.setVisible(bool(warning))
        self.scientific_ack.setVisible(bool(warning))
        self.scientific_ack.setChecked(False)
        self.consent.setChecked(False)
        self.trust.setChecked(False)
        self.confirm.setChecked(False)
        self.engine_details.setText('AI engine: ' + engine['interpreter'])
        coverage = 'whole original volume' if source.slice_index is None else f'axial slice {source.slice_index + 1} only'
        self.report.setPlainText(f'Original source: {snapshot.name}\nShape z/y/x: {snapshot.values.shape}\n'
            f'Declared quantity: {snapshot.semantics.quantity}; unit: {snapshot.semantics.unit_label}\n'
            f'Coverage: {coverage}\nEngine: {engine["interpreter"]}\nDevice: {self.device.currentData()}\n'
            f'Model review SHA-256: {review.sha256}\n\n' + json.dumps(review.description, indent=2))

    def _prepare_failed(self, error):
        self.review = self.source = self.engine = None
        self._failure = str(error)
        self.report.setPlainText(str(error))
        if not self.guided:
            QMessageBox.warning(self, 'Cannot review prediction', str(error))

    def setup_engine(self):
        from piriview.ui.ai_runtime import AIRuntimeDialog
        dialog = AIRuntimeDialog(self.service, self)
        dialog.exec()
        dialog.deleteLater()
        self.invalidate()

    def manage_models(self):
        from piriview.ui.ai_models import AIModelManagerDialog
        dialog = AIModelManagerDialog(self.registry, self.service.profile_id, self,
            workflow_registry=self.workflow_registry, runtime_service=self.service)
        dialog.exec()
        dialog.deleteLater()
        if self.guided:
            from piriview.ui.ai_choices import segmentation_choices
            previous = self.selected_choice()
            self.choices = segmentation_choices(self.registry, self.workflow_registry)
            self.component.blockSignals(True)
            self.component.clear()
            for choice in self.choices:
                self.component.addItem(choice.title, choice.component_id)
            index = next((i for i, c in enumerate(self.choices) if c == previous), -1)
            self.component.setCurrentIndex(index)
            self.component.blockSignals(False)
        self.invalidate()

    def resolve_setup(self):
        if self.service.configuration() is None:
            self.setup_engine()
        elif not self.input.currentData():
            self.readiness.setText('Open an original CT in the main viewer, then reopen AI Segmentation.')
        else:
            self.manage_models()

    def start(self):
        if self.source is None or not self.confirm.isChecked() or not self.trust.isChecked():
            return
        try:
            current = self.imaging.acquire_quantitative_snapshot(self.input.currentData(), self.source.snapshot.revision)
            if current.owner_key != self.source.snapshot.owner_key:
                raise ValueError('Original source changed; review again.')
            review, source, engine, device = self.review, self.source, self.engine, self.device.currentData()
            initiated_by = Attribution.capture(self.controller.current_user) if self.controller else None
            submit = self.service.submit_workflow if self.workflow_reference else self.service.submit_prediction
            registry = self.workflow_registry if self.workflow_reference else self.registry
            extra = {'scientific_acknowledged': self.scientific_ack.isChecked()} if self.workflow_reference else {}
            project = self.controller.projects.provenance if self.controller else None
            extra['project_id'] = project.project_id if project else None
            self.job_id = run_import_task(self, 'Checking reviewed source/model binding…', lambda: submit(
                registry, review, source, device=device, trusted=True, expected_config=engine,
                initiated_by=initiated_by, **extra), title='Start prediction')
            self.consent.setChecked(False)
            self.trust.setChecked(False)
        except (ValueError, OSError, RuntimeError, RegistryError, WorkflowError) as error:
            if self.guided:
                self._prepare_failed(error)
                self.consent.setChecked(False)
            else:
                QMessageBox.warning(self, 'Cannot start prediction', str(error))
        self.refresh()

    def discard(self):
        self.invalidate()

    def refresh(self, *_):
        if self.source is not None and (self.source.epoch != self.service.prediction_epoch or self.engine != self.service.configuration()):
            self.invalidate()
            return
        job = next((j for j in self.service.jobs() if j.job_id == self.job_id), None)
        active = (job is not None and job.state in ACTIVE) or self._check_task is not None
        for control in (self.component, self.input, self.device, self.review_button):
            control.setEnabled(not active)
        self.component.setEnabled(not active and (self.guided or not self.workflow_reference))
        two_d = self._dimensions.get(self.component.currentData(), False)
        self.slice.setEnabled(two_d and not active)
        self.consent.setEnabled(self.source is not None and not active and not self.job_id)
        for button in (self.setup_button, self.manage_button, self.retry_button, self.fix_button):
            button.setEnabled(not active)
        self.confirm.setEnabled(self.source is not None and not active)
        self.trust.setEnabled(self.review is not None and not active)
        self.scientific_ack.setEnabled(self.review is not None and not active)
        warning = self.review.description['workflow']['policies'].get('scientific_warning') if self.review and self.workflow_reference else None
        self.start_button.setEnabled(self.source is not None and self.engine is not None and
                                     self.confirm.isChecked() and self.trust.isChecked() and not active and
                                     (not warning or self.scientific_ack.isChecked()))
        self.cancel_button.setEnabled(self.job_id is not None)
        outputs = self.service.pending_predictions(self.job_id)
        if outputs and self._outputs_job != self.job_id:
            if self.guided:
                available = self.screen().availableGeometry().height() - 80
                self.resize(self.width(), min(max(self.height(), 760), max(360, available)))
            self._outputs_job = self.job_id
            self.output.blockSignals(True)
            self.output.clear()
            for p in outputs:
                coverage = ('Full CT volume' if p.source.slice_index is None else f'Axial slice {p.source.slice_index + 1} only')
                title = p.output_id.replace('_', ' ').title() + ' — ' + coverage if self.guided else p.output_id + ' — ' + p.labels.coverage
                self.output.addItem(title, p.output_id)
            self.output.blockSignals(False)
            self.output_changed()
        self.output_reviewed.setEnabled(bool(outputs))
        self.accept_button.setEnabled(self.controller is not None and bool(outputs) and
                                      {p.output_id for p in outputs} <= self._reviewed_outputs)
        self.empty_space.setVisible(not outputs)
        if self.guided:
            self.consent.setVisible(not self.job_id and not self._accepted)
            self.progress.setVisible(active)
            for widget in (self.output, self.output_reviewed, self.accept_button, self.preview, self.preview_slice, self.legend):
                widget.setVisible(bool(outputs))
            self.fix_button.setVisible(bool(self._failure))
            self.fix_button.setText('AI engine setup…' if self.service.configuration() is None else 'Resolve setup…')
            self.start_button.setEnabled(self.start_button.isEnabled() and not self.job_id)
            if self._closing is not None:
                status = 'Finishing file checks before closing…'
            elif self._check_task is not None:
                status = 'Checking input and exact model files…'
            elif active:
                status = 'Running segmentation… You can cancel below.'
            elif outputs:
                status = f'{len(self._reviewed_outputs)} of {len(outputs)} results reviewed. Inspect each result, then accept.'
            elif self._accepted:
                status = 'Segmentations accepted. They are available in the Segmentation palette. Save the project to keep them.'
            elif self._failure:
                status = 'Needs attention: ' + self._failure
            elif job and job.state != 'succeeded':
                status = f'{job.state.title()}: {job.message}'
            elif self.review:
                status = 'Checks passed. Confirm input suitability and model trust, then run.'
            else:
                status = 'Select an original CT and a model or saved workflow.'
            self.readiness.setText(status)
        if job:
            text = f'{job.state.upper()} — {job.message}\nJob: {job.job_id}'
            if job.result:
                text += '\n\n' + json.dumps(job.result, indent=2)
            if self.report.toPlainText() != text:
                self.report.setPlainText(text)
            pending = self.selected_pending()
            if pending is not None and self._shown_job != (job.job_id, pending.output_id):
                self._shown_job = (job.job_id, pending.output_id)
                self.preview_slice.setRange(0, pending.labels.values.shape[0]-1)
                self.preview_slice.setEnabled(pending.labels.values.shape[0] > 1)
                self.preview_slice.setValue(pending.labels.values.shape[0]//2)
                self.draw_preview()
            elif pending is None and self._shown_job is not None:
                self._shown_job = None
                self.preview.clear()
                self.preview.setText('Prediction discarded')
                self.preview_slice.setEnabled(False)

    def selected_pending(self):
        return next((p for p in self.service.pending_predictions(self.job_id)
                     if p.output_id == self.output.currentData()), None)

    def output_changed(self, *_):
        self._shown_job = None
        self.output_reviewed.blockSignals(True)
        self.output_reviewed.setChecked(self.output.currentData() in self._reviewed_outputs)
        self.output_reviewed.blockSignals(False)
        pending = self.selected_pending()
        if pending is not None:
            self.preview_slice.blockSignals(True)
            self.preview_slice.setRange(0, pending.labels.values.shape[0] - 1)
            self.preview_slice.setValue(pending.labels.values.shape[0] // 2)
            self.preview_slice.blockSignals(False)
        self.draw_preview()

    def mark_output_reviewed(self, checked):
        key = self.output.currentData()
        if key is not None:
            if checked:
                self._reviewed_outputs.add(key)
            else:
                self._reviewed_outputs.discard(key)
        self.refresh()

    def accept_outputs(self):
        from piriview.ai.execution.adoption import prepare_adoption
        pending = self.service.pending_predictions(self.job_id)
        if self.controller is None or not pending or not {p.output_id for p in pending} <= self._reviewed_outputs:
            return
        try:
            attribution = Attribution.capture(self.controller.current_user)
            revision = self.controller.segmentation.revision
            prepared = run_import_task(self, 'Preparing reviewed segmentations…',
                lambda: prepare_adoption(pending, attribution, revision), title='Accept predictions')
            identities = self.controller.accept_ai_predictions(self.service, prepared)
            self.job_id = None
            self.invalidate()
            self.auto_check.stop()
            self._accepted = True
            self.report.setPlainText(f'Accepted {len(identities)} new segmentation(s). Available in the Segmentation palette. Save the project to retain masks and prediction provenance.')
        except (ValueError, RuntimeError, OSError) as error:
            QMessageBox.warning(self, 'Cannot accept predictions', str(error))
        self.refresh()

    def draw_preview(self, *_):
        pending = self.selected_pending()
        if pending is not None:
            from .prediction_preview import draw_prediction_preview
            draw_prediction_preview(self.preview, self.legend, pending, self.preview_slice.value(), guided=self.guided)

    def done(self, result):
        self.auto_check.stop()
        self._closed = True
        if self._check_task is not None:
            self._closing = result
            self.refresh()
            return
        self.timer.stop()
        if self.job_id:
            self.service.discard_prediction(self.job_id)
        self.source = None
        self.preview.clear()
        super().done(result)
