"""Bounded package card form and schema-validated technical JSON editor."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QTabWidget, QVBoxLayout, QWidget,
)

from piriview.ai.builder import ModelPackageBuilder, derive_package, validate_package
from piriview.ai.contracts import ContractError, encode_record, strict_json_loads
from piriview.ai.registry import RegistryError
from piriview.ui.background import run_import_task
from piriview.ui.icons import set_button_icon


CARD_FIELDS = (
    ("organization", "Organization"), ("license", "License / permission"),
    ("intended_use", "Intended use"), ("architecture", "Architecture"),
    ("training_data", "Training data (aggregate description only)"),
    ("annotations", "Annotation method"), ("partitions", "Train / validation / test partitions"),
    ("training_recipe", "Training recipe / augmentation / optimization"),
    ("software_versions", "Training software versions"),
    ("evaluation", "Evaluation protocol and results"),
    ("limitations", "Limitations and known failures"),
)


class ModelPackageBuilderDialog(QDialog):
    """A portable draft is exported first; registry import is a separate action."""

    def __init__(self, registry, parent=None, *, install_id=None):
        super().__init__(parent)
        self.registry = registry
        self.install_id = install_id
        self.builder = ModelPackageBuilder(registry)
        self.original = None if install_id is None else registry.load_record(install_id)
        self._loaded = self.original
        self.exported_folder = None
        self.setWindowTitle("Model Package Builder — no execution")
        self.resize(860, 760)
        layout = QVBoxLayout(self)
        note = QLabel("Save a portable model.json and its explicitly declared artifacts. "
                      "Missing scientific details stay undocumented. Changed installed metadata needs a new version. "
                      "Technical declarations do not qualify a runtime or validate a model.")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        card = QWidget()
        form = QFormLayout(card)
        self.fields = {}
        for key, label in (("package_id", "Package ID"), ("model_version", "Model version"),
                           ("display_name", "Display name"), ("authors", "Authors (one per line)"),
                           ("references", "References (one per line)"), ("status", "Evidence status"), *CARD_FIELDS):
            editor = QLineEdit() if key in {"package_id", "model_version", "display_name", "status"} else QPlainTextEdit()
            if isinstance(editor, QPlainTextEdit):
                editor.setMaximumHeight(72)
            editor.setAccessibleName(label)
            editor.setToolTip("Leave undocumented scientific details blank; do not invent values.")
            self.fields[key] = editor
            form.addRow(label, editor)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(card)
        self.tabs.addTab(scroll, "Model card")
        self.technical = QPlainTextEdit()
        self.technical.setAccessibleName("Schema-2 technical components, lineage and unresolved fields")
        self.technical.setToolTip("Explicit typed ports, labels, adapter settings and exact artifacts; no commands.")
        self.tabs.addTab(self.technical, "Technical declarations (JSON)")
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setAccessibleName("Validated canonical package JSON preview")
        self.tabs.addTab(self.preview, "Validated model.json")
        location = QHBoxLayout()
        self.source = QLineEdit()
        self.source.setAccessibleName("Artifact source folder")
        location.addWidget(QLabel("Artifact source:"))
        location.addWidget(self.source, 1)
        browse = self._button("Browse…", "open", "Select the root containing the declared relative artifact paths", self._browse)
        location.addWidget(browse)
        layout.addLayout(location)
        self.review = QCheckBox("I reviewed the exported metadata/artifacts for privacy and permission to export.")
        self.review.setAccessibleName("Confirm package privacy and export permission review")
        layout.addWidget(self.review)
        actions = QHBoxLayout()
        metadata_actions = QHBoxLayout()
        self.recover_button = self._button(
            "Recover imported settings", "check",
            "Fill missing execution settings from the retained donor manifest for review; installed files stay unchanged",
            self.recover_settings,
        )
        self.recover_button.setEnabled(install_id is not None and self.original.KIND == "package_draft"
                                       and "org.piriview.legacy" in self.original.extensions)
        metadata_actions.addWidget(self.recover_button)
        metadata_actions.addWidget(self._button("Fingerprint declared files", "check", "Calculate sizes and hashes only for explicit artifact paths", self.fingerprint))
        metadata_actions.addWidget(self._button("Save model JSON…", "save", "Save validated metadata without copying weights", self.save_json))
        layout.addLayout(metadata_actions)
        for title, icon, tip, action in (
            ("Load model JSON…", "open", "Load adjacent schema-2 model JSON without executing code", self.load_json),
            ("Validate / preview", "check", "Validate fields and show the exact canonical JSON", self.validate_preview),
            ("Export package folder…", "save", "Create a new portable folder; import it separately in Model Manager", self.export_package),
            ("Close", "close", "Close the builder without changing installed packages", self.reject),
        ):
            actions.addWidget(self._button(title, icon, tip, action))
        layout.addLayout(actions)
        self.set_record(self.original)
        if install_id:
            self.source.setText(str(registry.get_entry(install_id).managed_path))

    def _button(self, title, icon, tip, callback):
        button = QPushButton(title)
        set_button_icon(button, icon)
        button.setToolTip(tip)
        button.setAccessibleName(title.rstrip("…"))
        button.clicked.connect(callback)
        return button

    def set_record(self, record):
        self._loaded = record
        data = {} if record is None else record.to_dict()
        card = data.get("publisher_card", {})
        for key, editor in self.fields.items():
            value = data.get(key, card.get(key))
            if key in {"authors", "references"}:
                value = "\n".join(value or [])
            elif value is not None and not isinstance(value, str):
                value = json.dumps(value, indent=2, ensure_ascii=False)
            if isinstance(editor, QLineEdit):
                editor.setText(value or "")
            else:
                editor.setPlainText(value or "")
        technical = {key: data.get(key, default) for key, default in (
            ("kind", "package_draft"), ("components", []), ("lineage", {}),
            ("required_features", []), ("extensions", {}))}
        if technical["kind"] == "package_draft":
            technical["unresolved"] = data.get("unresolved", ["Runtime and technical declarations require review."])
        self.technical.setPlainText(json.dumps(technical, indent=2, ensure_ascii=False))
        self.preview.clear()

    def record(self):
        technical = strict_json_loads(self.technical.toPlainText())
        if not isinstance(technical, dict):
            raise RegistryError("builder_technical", "Technical declarations must be a JSON object.")
        allowed = {"kind", "components", "lineage", "required_features", "extensions", "unresolved"}
        if set(technical) - allowed:
            raise RegistryError("builder_technical", "Unexpected technical field; identity and card are edited in the form.")
        data = {"format": "piriview.ai", "schema_version": "2.0", **technical}
        card = {} if self._loaded is None else self._loaded.publisher_card.to_dict()
        for key, editor in self.fields.items():
            text = editor.text().strip() if isinstance(editor, QLineEdit) else editor.toPlainText().strip()
            if key in {"package_id", "model_version", "display_name"}:
                data[key] = text
            elif key in {"authors", "references"}:
                card[key] = [line.strip() for line in text.splitlines() if line.strip()]
            else:
                old = card.get(key)
                if key not in card and not text and key not in {"organization", "license", "status", "intended_use"}:
                    continue
                # Preserve structured source claims if the form did not change them.
                if old is not None and not isinstance(old, str) and text == json.dumps(old, indent=2, ensure_ascii=False):
                    continue
                card[key] = text or None
        data["publisher_card"] = card
        return validate_package(data) if self.original is None else derive_package(self.original, data)

    def validate_preview(self):
        try:
            record = self.record()
            self.preview.setPlainText(encode_record(record).decode("utf-8"))
            self.tabs.setCurrentWidget(self.preview)
            return record
        except (ContractError, RegistryError, ValueError) as error:
            QMessageBox.warning(self, "Package needs review", str(error))
            return None

    def _browse(self):
        path = QFileDialog.getExistingDirectory(self, "Select artifact source root")
        if path:
            self.source.setText(path)

    def load_json(self):
        path, _ = QFileDialog.getOpenFileName(self, "Load adjacent model.json", "", "JSON (*.json)")
        if not path:
            return
        try:
            if Path(path).stat().st_size > 2 * 1024**2:
                raise RegistryError("builder_size", "Model JSON exceeds 2 MiB.")
            self.set_record(validate_package(Path(path).read_bytes()))
            if self.original is None:
                self.source.setText(str(Path(path).parent))
        except (OSError, ContractError, RegistryError) as error:
            QMessageBox.warning(self, "Cannot load model JSON", str(error))

    def export_package(self):
        record = self.validate_preview()
        if record is None:
            return
        if not self.review.isChecked():
            QMessageBox.warning(self, "Review required", "Confirm privacy and export permission review first.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Choose a new package folder name", "", "Package folder (*)")
        if not path:
            return
        source = Path(self.source.text())
        try:
            self.exported_folder = run_import_task(
                self, "Verifying and copying declared deployment artifacts…",
                lambda: self.builder.export_folder(record, source, Path(path), privacy_license_reviewed=True),
                title="Build portable AI package",
            )
        except (OSError, RegistryError, ContractError) as error:
            QMessageBox.warning(self, "Package export failed", str(error))
            return
        QMessageBox.information(self, "Package exported", f"Saved to {path}.\nUse Import folder in Model Manager to register it. Old packages/workflows are unchanged.")

    def recover_settings(self):
        try:
            candidate = self.record()
            updated = self.builder.recover_imported_settings(self.install_id, candidate)
            if updated == candidate:
                QMessageBox.information(self, "Imported settings", "No additional documented settings were found.")
                return
            self.set_record(updated)
            self.validate_preview()
            QMessageBox.information(
                self, "Imported settings recovered",
                "Documented settings are filled in this editor as a new draft version. "
                "Review the preview, then export the package folder and import it in Model Manager. "
                "Runtime qualification is still pending; Run remains unavailable.",
            )
        except (OSError, ValueError, ContractError, RegistryError) as error:
            QMessageBox.warning(self, "Cannot recover imported settings", str(error))

    def fingerprint(self):
        record = self.validate_preview()
        if record is None:
            return
        source = Path(self.source.text())
        try:
            updated = run_import_task(self, "Hashing explicitly declared artifact files…",
                                      lambda: self.builder.fingerprint_declared_files(record, source),
                                      title="Fingerprint AI artifacts")
            if self.original is not None:
                updated = derive_package(self.original, updated.to_dict())
            self.set_record(updated)
            self.validate_preview()
        except (OSError, RegistryError, ContractError) as error:
            QMessageBox.warning(self, "Cannot fingerprint files", str(error))

    def save_json(self):
        record = self.validate_preview()
        if record is None:
            return
        if not self.review.isChecked():
            QMessageBox.warning(self, "Review required", "Confirm privacy and export permission review first.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save model metadata as a new JSON file", "model.json", "JSON (*.json)")
        if not path:
            return
        try:
            target = Path(path).absolute()
            if target.resolve().is_relative_to(self.registry.root):
                raise RegistryError("builder_destination", "Do not write directly into the managed AI registry.")
            with target.open("xb") as stream:
                stream.write(encode_record(record))
        except (OSError, RegistryError) as error:
            QMessageBox.warning(self, "Cannot save model JSON", str(error))
