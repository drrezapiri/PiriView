"""Review import roles/associations and preview a staged workspace change."""
from dataclasses import replace

from piriview.ui.icons import set_button_icon
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QHBoxLayout, QLabel, QMessageBox, QPushButton, QFileDialog, QInputDialog, QSlider, QTableWidget,
    QTableWidgetItem, QTextEdit, QVBoxLayout, QHeaderView, QWidget)

from piriview.app.importing import ImportRole
from piriview.app.import_session import ImportSession
from piriview.imaging.file_loader import OPEN_FILTER
from piriview.imaging.file_models import ImageKind
from piriview.app.import_preview import ImportPreviewSession
from piriview.rendering.grayscale import render_grayscale_slice
from piriview.rendering.segmentation import render_label_overlays
from piriview.rendering.pet import render_pet_slice
from piriview.ui.background import run_import_task
from piriview.ui.viewport import ViewportWidget
from piriview.ui.segment_associations import AssociationDialog
from piriview.app.segment_associations import AssociationOption
from piriview.segmentation.models import SegmentAssociation


class ImportPreviewDialog(QDialog):
    """The controller supplies a staged read model; this window owns no live data."""
    def __init__(self, controller, prepared, parent=None, *, association_review=False):
        super().__init__(parent)
        self.setWindowTitle("Preview associations" if association_review else "Review import preview")
        self.resize(780, 730)
        self.session = ImportPreviewSession(controller.imaging, prepared)
        layout = QVBoxLayout(self)
        mode = "Replace: discard every previous series, fusion, link and viewport setting." if prepared.replace_workspace else "Add: retain existing series and viewport settings."
        if association_review:
            mode = "Preview only. Close this window to return to the association choices."
        label = QLabel(mode + "\nCheck the mask overlay against the image before opening. No registration is performed.")
        label.setWordWrap(True)
        layout.addWidget(label)
        row = QHBoxLayout()
        self.series_combo, self.orientation_combo = QComboBox(), QComboBox()
        for identity, description in self.session.sources:
            self.series_combo.addItem(description or identity, identity)
        for value in ("axial", "coronal", "sagittal"):
            self.orientation_combo.addItem(value.title(), value)
        row.addWidget(self.series_combo, 1)
        row.addWidget(self.orientation_combo)
        layout.addLayout(row)
        self.viewport = ViewportWidget(0)
        layout.addWidget(self.viewport, 1)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        layout.addWidget(self.slider)
        self.notes = QTextEdit()
        self.notes.setReadOnly(True)
        self.notes.setMaximumHeight(90)
        self.notes.setPlainText("\n".join(prepared.notices) or "All selected images decoded successfully.")
        layout.addWidget(self.notes)
        self.association_status = QTextEdit()
        self.association_status.setReadOnly(True)
        self.association_status.setMaximumHeight(80)
        layout.addWidget(self.association_status)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Return to associations" if association_review else
            "Replace workspace" if prepared.replace_workspace else "Add to workspace")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.series_combo.currentIndexChanged.connect(self._source_changed)
        self.orientation_combo.currentIndexChanged.connect(self._orientation_changed)
        self.slider.valueChanged.connect(self._render)
        self.viewport.slice_step.connect(lambda cell_id, delta: self.slider.setValue(self.slider.value() + delta))
        self.viewport.view_requested.connect(self._change_view)
        self._source_changed()

    def _change_view(self, cell_id, action, x, y, steps):
        self.session.navigation.change_view(cell_id, action, x, y, steps)
        self.viewport.set_view_transform(self.session.navigation.view_transform(cell_id),
            (self.series_combo.currentData(), self.orientation_combo.currentData()))

    def _source_changed(self):
        self.session.select_source(0, self.series_combo.currentData())
        dataset = self.session.dataset(0)
        available = dataset is not None and dataset.mpr_geometry is not None
        self.orientation_combo.setEnabled(available)
        self.orientation_combo.setCurrentIndex(0)
        self._orientation_changed()

    def _orientation_changed(self):
        dataset = self.session.dataset(0)
        if dataset is None:
            self.viewport.clear_image()
            return
        axis = self.orientation_combo.currentIndex()
        self.slider.blockSignals(True)
        self.slider.setRange(0, dataset.shape[axis] - 1)
        self.slider.setValue(dataset.shape[axis] // 2)
        self.slider.blockSignals(False)
        self._render()

    def _render(self):
        self.session.set_plane(0, self.orientation_combo.currentData(), self.slider.value())
        frame = self.session.frame(0)
        if frame is None:
            return
        plane = frame.plane
        self.viewport.set_view_transform(self.session.navigation.view_transform(0),
            (self.series_combo.currentData(), plane.orientation))
        status = self.session.association_status(0)
        self.association_status.setPlainText(status)
        self.association_status.setVisible(bool(status))
        if frame.kind == ImageKind.COLOR:
            rendered = frame.color_pixels
        elif frame.kind == ImageKind.SEGMENTATION:
            rendered = plane.pixels
        elif frame.pet_display is not None:
            rendered = render_pet_slice(plane.pixels, frame.pet_display, invert=frame.invert)
        else:
            rendered = render_grayscale_slice(plane.pixels, window_center=frame.window_center,
                window_width=frame.window_width, invert=frame.invert)
        rendered = render_label_overlays(rendered, frame.label_planes)
        self.viewport.set_rgb_image(rendered, pixel_spacing=plane.pixel_spacing,
            info_text=f"{plane.label} · {plane.slice_index + 1}/{plane.slice_count} · import preview")


class GeometryReviewDialog(QDialog):
    """Bounded geometry choice using the existing staged import preview."""
    def __init__(self, controller, session, identity, parent=None):
        super().__init__(parent)
        self.controller, self.session, self.identity = controller, session, identity
        self.assessment = session.geometry_assessment(identity)
        if self.assessment is None or not self.assessment.candidates:
            raise ValueError("No bounded geometry correction is available for review")
        self.setWindowTitle("Segmentation orientation requires review")
        self.resize(650, 420)
        layout = QVBoxLayout(self)
        reordered = any(item.permutation != ("X", "Y", "Z") for item in self.assessment.candidates)
        lead = "Axes appear reordered. " if reordered else "Segmentation orientation requires review. "
        summary = QLabel(lead + "Choose Original and preview it, then choose a proposed correction and preview it "
                         "against the same source image. Preview never changes this choice or the live workspace.")
        summary.setWordWrap(True)
        layout.addWidget(summary)
        self.options = QComboBox()
        self.options.addItem("Original segmentation — retain original geometry", "retain-original")
        for candidate in self.assessment.candidates:
            self.options.addItem("Proposed correction: " + candidate.description, candidate.candidate_id)
        layout.addWidget(self.options)
        self.technical = QTextEdit()
        self.technical.setReadOnly(True)
        self.technical.setMaximumHeight(180)
        layout.addWidget(self.technical)
        preview = QPushButton("Preview selected against source image…")
        preview.clicked.connect(self._preview)
        layout.addWidget(preview)
        note = QLabel("To reject this association, close this review and choose Independent segmentation view.")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Use selected option")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.options.currentIndexChanged.connect(self._describe)
        self._describe()

    @property
    def decision(self):
        return self.options.currentData()

    def _describe(self):
        selected = next((item for item in self.assessment.candidates
                         if item.candidate_id == self.decision), None)
        if selected is None:
            text = "Original shape: " + str(self.assessment.provenance.original_shape)
        else:
            text = (selected.description + "\nAxis order: " + " ← ".join(selected.permutation)
                    + "\nFlips: " + (", ".join(selected.flips) or "none")
                    + "\n" + "\n".join(selected.evidence))
        text += "\n\nOriginal affine:\n" + "\n".join(str(row) for row in self.assessment.provenance.original_affine)
        self.technical.setPlainText(text)

    def _preview(self):
        try:
            choices = tuple(
                replace(choice, reviewed=True, geometry_decision=self.decision)
                if choice.candidate_id == self.identity else
                replace(choice, role=ImportRole.IGNORE, reviewed=True)
                if choice.role == ImportRole.SEGMENTATION else replace(choice, reviewed=True)
                for choice in self.session.choices())
            prepared = run_import_task(self, "Preparing geometry comparison…",
                lambda cancel: self.controller.prepare_import(self.session.scan, choices,
                    replace_workspace=self.session.replace_workspace, cancel=cancel), cancellable=True)
            preview = ImportPreviewDialog(self.controller, prepared, self, association_review=True)
            preview.exec()
            preview.deleteLater()
        except Exception as error:
            QMessageBox.warning(self, "Could not preview geometry", str(error))


class ImportReviewDialog(QDialog):
    EXISTING = "__choose_existing_reference__"

    def __init__(self, controller, scan=None, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.session = ImportSession(controller.imaging, scan)
        self.prepared = None
        self.setWindowTitle("Open selection")
        self.resize(1150, 700)
        layout = QVBoxLayout(self)
        toolbar = QHBoxLayout()
        self.add_files_button = QPushButton("Add files…")
        self.add_folder_button = QPushButton("Add folder…")
        self.remove_button = QPushButton("Remove selected")
        self.clear_button = QPushButton("Clear list")
        self.add_files_button.clicked.connect(self._add_files)
        self.add_folder_button.clicked.connect(self._add_folder)
        self.remove_button.clicked.connect(self._remove_selected)
        self.clear_button.clicked.connect(self._clear_list)
        for button, icon in ((self.add_files_button, "add"), (self.add_folder_button, "open"), (self.remove_button, "remove"), (self.clear_button, "clear")):
            set_button_icon(button, icon)
        for button in (self.add_files_button, self.add_folder_button, self.remove_button, self.clear_button):
            button.setAutoDefault(False)
            toolbar.addWidget(button)
        toolbar.addStretch(1)
        self.bulk_role = QComboBox()
        self.bulk_role.addItem("Set selected role…", None)
        for role in ImportRole:
            self.bulk_role.addItem(role.value, role.value)
        self.bulk_role.activated.connect(self._set_selected_role)
        toolbar.addWidget(self.bulk_role)
        layout.addLayout(toolbar)
        row = QHBoxLayout()
        row.addWidget(QLabel("Open mode"))
        self.mode = QComboBox()
        self.mode.addItem("Add to current workspace", False)
        self.mode.addItem("Replace workspace — clear all previous state", True)
        self.mode.setCurrentIndex(1 if self.session.replace_workspace else 0)
        self.mode.currentIndexChanged.connect(self._mode_changed)
        row.addWidget(self.mode, 1)
        layout.addLayout(row)
        hint = QLabel("Build a batch with files and folders, then choose image or segmentation roles. "
                      "Suggested references require review. Remove/Clear affect this pending list only.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Source / component", "Open as", "Reference / associated images", "Matching / review"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(1, 155)
        self.table.setColumnWidth(3, 275)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self.table.currentCellChanged.connect(self._show_details)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        layout.addWidget(self.table, 1)
        self.details = QTextEdit()
        self.details.setReadOnly(True)
        self.details.setMaximumHeight(95)
        layout.addWidget(self.details)
        self.reviewed = QCheckBox("I reviewed the coordinate assumptions and every selected mask/image association.")
        layout.addWidget(self.reviewed)
        self.issues = QTextEdit()
        self.issues.setReadOnly(True)
        self.issues.setMaximumHeight(70)
        layout.addWidget(self.issues)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Prepare and preview…")
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setDefault(True)
        self.buttons.accepted.connect(self._prepare)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.roles, self.targets = [], []
        self.associate_buttons, self.geometry_buttons = [], []
        self._build_rows()

    @property
    def scan(self):
        return self.session.scan

    def _invalidate_review(self):
        self.reviewed.setChecked(False)
        self.prepared = None

    def _selected_ids(self):
        rows = sorted({index.row() for index in self.table.selectionModel().selectedRows()})
        candidates = self.scan.candidates
        return tuple(candidates[row].key for row in rows if row < len(candidates))

    def _selection_changed(self):
        selected = bool(self.table.selectionModel().selectedRows())
        self.remove_button.setEnabled(selected)
        self.bulk_role.setEnabled(selected)

    def _build_rows(self):
        self._invalidate_review()
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        self.table.setRowCount(len(self.scan.candidates))
        self.roles, self.targets = [], []
        self.associate_buttons, self.geometry_buttons = [], []
        self.ct_checks = {}
        for row, candidate in enumerate(self.scan.candidates):
            item = QTableWidgetItem(candidate.name)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            item.setToolTip(candidate.summary)
            self.table.setItem(row, 0, item)
            role, target = QComboBox(), QComboBox()
            for value in ImportRole:
                if value != ImportRole.SEGMENTATION or candidate.file_volume is not None and candidate.file_volume.can_segment:
                    role.addItem(value.value, value.value)
            role.setCurrentIndex(role.findData(self.session.choice(candidate.key).role.value))
            role.currentIndexChanged.connect(lambda _, identity=candidate.key, widget=role: self._role_changed(identity, widget))
            target.currentIndexChanged.connect(lambda _, identity=candidate.key, widget=target: self._target_changed(identity, widget))
            self.roles.append(role)
            self.targets.append(target)
            self.table.setCellWidget(row, 1, role)
            wrapper = QWidget()
            target_layout = QVBoxLayout(wrapper)
            target_layout.setContentsMargins(0, 0, 0, 0)
            target_layout.addWidget(target)
            if candidate.can_review_ct:
                check = QCheckBox("Confirm CT modality")
                check.setToolTip("Identify this scalar image as CT. HU calibration requires separate evidence.")
                check.toggled.connect(lambda enabled, identity=candidate.key: self._ct_changed(identity, enabled))
                target_layout.addWidget(check)
                self.ct_checks[candidate.key] = check
            associate = QPushButton("Associate with images…")
            associate.setAutoDefault(False)
            associate.clicked.connect(lambda checked=False, identity=candidate.key: self._associate(identity))
            target_layout.addWidget(associate)
            self.associate_buttons.append(associate)
            geometry = QPushButton("Review geometry…")
            geometry.setAutoDefault(False)
            geometry.clicked.connect(lambda checked=False, identity=candidate.key: self._review_geometry(identity))
            target_layout.addWidget(geometry)
            self.geometry_buttons.append(geometry)
            self.table.setCellWidget(row, 2, wrapper)
            status = QTableWidgetItem()
            status.setFlags(status.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(row, 3, status)
        self.table.blockSignals(False)
        self._refresh_choices()
        self.issues.setPlainText("\n".join(self.scan.issues) or f"{len(self.scan.candidates)} items in the pending list.")
        self.clear_button.setEnabled(bool(self.scan.candidates or self.scan.issues))
        self._selection_changed()
        if self.scan.candidates:
            self.table.setCurrentCell(0, 0)
        else:
            self.details.setPlainText("Add files or a folder to begin. The current workspace remains unchanged until the final import.")

    def _refresh_choices(self):
        self._invalidate_review()
        options = [(item.key, item.name) for item in self.session.image_candidates()]
        existing = {item.dataset_id: item for item in self.session.existing_references()}
        for row, (candidate, target) in enumerate(zip(self.scan.candidates, self.targets)):
            choice = self.session.choice(candidate.key)
            role = self.roles[row]
            role.blockSignals(True)
            role.setCurrentIndex(role.findData(choice.role.value))
            role.blockSignals(False)
            target.blockSignals(True)
            target.clear()
            if choice.role == ImportRole.SEGMENTATION:
                target.addItem("Needs selection…", None)
                target.addItem("Independent segmentation view", "")
                suggestion = self.session.suggestion(candidate.key)
                suggested = suggestion.candidates if suggestion is not None else ()
                for identity, name in options:
                    target.addItem(("Suggested: " if identity in suggested else "") + name, identity)
                if choice.target_id in existing and choice.target_id not in dict(options):
                    target.addItem("Already open: " + existing[choice.target_id].description, choice.target_id)
                if existing:
                    target.addItem("Use an already-open image…", self.EXISTING)
                target.setCurrentIndex(max(0, target.findData(choice.target_id)))
            else:
                target.addItem("—", "")
            target.setEnabled(choice.role == ImportRole.SEGMENTATION)
            if candidate.key in self.ct_checks:
                check = self.ct_checks[candidate.key]
                check.blockSignals(True)
                check.setChecked(choice.confirm_ct)
                check.blockSignals(False)
                check.setVisible(choice.role == ImportRole.IMAGE)
                current = self.session.imaging.series_by_id(candidate.key)
                check.setEnabled(not getattr(current, "ct_modality_reviewed", False))
                target.setVisible(choice.role == ImportRole.SEGMENTATION)
            self.associate_buttons[row].setVisible(choice.role == ImportRole.SEGMENTATION)
            self.associate_buttons[row].setEnabled(choice.target_id is not None)
            assessment = self.session.geometry_assessment(candidate.key)
            advanced = (assessment is not None and bool(assessment.candidates)
                        and assessment.provenance.assessment_status in {"unmatched", "ambiguous", "incompatible"})
            self.geometry_buttons[row].setVisible(advanced)
            self.geometry_buttons[row].setEnabled(advanced)
            target.blockSignals(False)
            message = self.session.message(candidate.key)
            self.table.item(row, 3).setText(message)
            self.table.item(row, 3).setToolTip(message)
        active = any(choice.role != ImportRole.IGNORE for choice in self.session.choices())
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(active)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.resizeRowsToContents()
        self._show_details(self.table.currentRow())

    def _show_details(self, row, *_):
        if 0 <= row < len(self.scan.candidates):
            item = self.scan.candidates[row]
            self.details.setPlainText(item.summary + "\n" + self.session.message(item.key))

    def _role_changed(self, identity, widget):
        self.session.set_role(identity, ImportRole(widget.currentData()))
        self._refresh_choices()

    def _ct_changed(self, identity, enabled):
        self.session.set_ct_modality(identity, enabled)
        self._refresh_choices()

    def _mode_changed(self):
        self.session.set_mode(self.mode.currentData())
        self._refresh_choices()

    def _target_changed(self, identity, widget):
        value = widget.currentData()
        if value == self.EXISTING:
            available = self.session.existing_references()
            labels = [f"{index + 1}: {item.description or item.dataset_id}" for index, item in enumerate(available)]
            selected, accepted = QInputDialog.getItem(self, "Choose an already-open image", "Reference image", labels, 0, False)
            if accepted and selected in labels:
                self.session.set_target(identity, available[labels.index(selected)].dataset_id)
        else:
            self.session.set_target(identity, value)
        self._refresh_choices()

    def _associate(self, identity):
        try:
            choice = self.session.choice(identity)
            if choice.target_id is None:
                raise ValueError("Choose a reference image or independent view first")
            labels = run_import_task(self, "Reading segmentation labels…", lambda: self.session.association_labels(identity))
            reference_id = choice.target_id or "draft:independent"
            candidates = {item.key: item.name for item in self.session.image_candidates()}
            existing = {item.dataset_id: item.description for item in self.session.existing_references()}
            name = candidates.get(reference_id, existing.get(reference_id, "Independent segmentation view"))
            options = [AssociationOption(reference_id, name + " (reference)", "Reference · review in preview")]
            status = "Checked in Prepare and preview; unresolved alignment stays pending"
            options.extend(AssociationOption(key, title, status) for key, title in candidates.items() if key != reference_id)
            extras = tuple(AssociationOption(key, "Already open: " + title, status) for key, title in existing.items()
                           if key not in candidates and key != reference_id)
            associations = choice.associations + (() if choice.reference_labels == () else (SegmentAssociation(reference_id, choice.reference_labels),))
            dialog = AssociationDialog(name, labels, tuple(options), associations, self, extra_options=extras)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                reference = next((a for a in dialog.selection if a.target_dataset_id == reference_id), None)
                self.session.set_associations(identity, reference.label_values if reference else (),
                    tuple(a for a in dialog.selection if a.target_dataset_id != reference_id))
                self._refresh_choices()
            dialog.deleteLater()
        except (ValueError, KeyError) as error:
            QMessageBox.warning(self, "Could not associate images", str(error))

    def _review_geometry(self, identity):
        try:
            dialog = GeometryReviewDialog(self.controller, self.session, identity, self)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.session.set_geometry_decision(identity, dialog.decision)
                self._refresh_choices()
            dialog.deleteLater()
        except (ValueError, KeyError) as error:
            QMessageBox.warning(self, "Geometry review unavailable", str(error))

    def _add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Add files to this batch", "", OPEN_FILTER)
        if paths:
            self.add_paths(paths)

    def _add_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Add folder — scan recursively")
        if folder:
            self.add_paths([folder])

    def add_paths(self, paths):
        try:
            additions = run_import_task(self, "Inspecting additions to the pending batch…", lambda cancel: self.session.batch.discover_additions(paths, cancel=cancel), cancellable=True)
            self.session.extend(additions)
            self._build_rows()
        except Exception as error:
            QMessageBox.warning(self, "Could not add selection", str(error))

    def _remove_selected(self):
        self.session.remove(self._selected_ids())
        self._build_rows()

    def _clear_list(self):
        self.session.clear()
        self._build_rows()

    def _set_selected_role(self, index):
        role = self.bulk_role.itemData(index)
        if role is not None:
            try:
                self.session.set_roles(self._selected_ids(), ImportRole(role))
            except ValueError as error:
                QMessageBox.warning(self, "Could not change selected roles", str(error))
            self.bulk_role.setCurrentIndex(0)
            self._refresh_choices()

    def choices(self):
        return self.session.choices(self.reviewed.isChecked())

    def _prepare(self):
        choices, replace_workspace = self.choices(), self.mode.currentData()
        scan = self.scan
        try:
            prepared = run_import_task(self, "Decoding images and validating labels… The current workspace is unchanged.",
                lambda cancel: self.controller.prepare_import(scan, choices, replace_workspace=replace_workspace, cancel=cancel), cancellable=True)
            preview = ImportPreviewDialog(self.controller, prepared, self)
            accepted = preview.exec() == QDialog.DialogCode.Accepted
            preview.deleteLater()
            if accepted:
                self.prepared = prepared
                self.accept()
        except Exception as error:
            QMessageBox.warning(self, "Import needs attention", str(error))
