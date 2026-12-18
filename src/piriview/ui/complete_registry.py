"""The Complete registry editor shared by experiment candidates and external imports."""
import json

from PySide6.QtCore import Qt, QSignalBlocker
from PySide6.QtWidgets import (QCheckBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QPlainTextEdit, QScrollArea, QTabWidget, QVBoxLayout, QWidget)

from piriview.ai.contracts.common import thaw_json
from piriview.ai.experiments.registry_sections import REQUIRED_FIELDS, SECTIONS, completeness, selection
from piriview.ai.registry_presentation import registry_section, registry_text


def label(text=""):
    widget = QLabel(text)
    widget.setWordWrap(True)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    return widget


class CompleteRegistryForm:
    """Host supplies the Complete/Details toggles, current draft, and edit callback."""

    def build_registry_form(self, layout):
        self.form = QScrollArea()
        self.form.setWidgetResizable(True)
        content = QWidget()
        content_layout = QVBoxLayout(content)
        self.fields = {}
        self.sections = {}
        self.section_status = {}
        self.technical_fields = {}
        titles = dict(name="Model name", version="Version", description="Description",
                      training_population="Training population", intended_population="Intended-use population",
                      intended_use="Intended use", limitations="Known limitations",
                      inclusion_exclusion="Inclusion / exclusion", authors="Authors (comma-separated)",
                      institution="Institution", notes="Notes", license="License", source="Source / DOI / URL",
                      contact="Contact / corresponding author", intended_setting="Intended setting / context",
                      inclusion_criteria="Inclusion criteria", exclusion_criteria="Exclusion criteria")
        for section in SECTIONS:
            title, keys, technical_key = section.title, section.fields, section.metadata_key
            group = QGroupBox(title)
            group_layout = QVBoxLayout(group)
            header = QHBoxLayout()
            included = QCheckBox("Included")
            included.setAccessibleName(title + " registry inclusion")
            included.setChecked(section.mandatory)
            included.setEnabled(not section.mandatory)
            included.setToolTip("Required registry/deployment information is always included" if section.mandatory else
                "Choose whether this optional section is included in the finalized model; draft values are retained")
            included.toggled.connect(lambda _checked, spec=section: self.change_inclusion(spec))
            status = label()
            status.setAccessibleName(title + " completeness")
            header.addWidget(included)
            header.addWidget(status, 1)
            group_layout.addLayout(header)
            body = QWidget()
            form = QFormLayout(body)
            group_layout.addWidget(body)
            self.sections[title] = included
            self.section_status[title] = status
            if technical_key:
                auto = QPlainTextEdit()
                auto.setReadOnly(True)
                auto.setAccessibleName(title + " automatically populated metadata")
                auto.setMinimumHeight(130)
                auto.setMaximumHeight(230)
                form.addRow("Automatically populated", auto)
                self.technical_fields[technical_key] = auto
            for key in keys:
                field = QLineEdit()
                field.setMaxLength(4096)
                field.setAccessibleName(titles[key])
                if key == "training_population":
                    field.setToolTip("Population actually represented in the training dataset")
                if key == "intended_population":
                    field.setToolTip("Population intended for use; it is not inferred from the training population")
                field.textChanged.connect(lambda _text, field_id=key: self.edit_field(field_id))
                self.fields[key] = field
                form.addRow(titles[key] + (" *" if key in REQUIRED_FIELDS else " (optional)"), field)
            content_layout.addWidget(group)
        content_layout.addStretch()
        self.form.setWidget(content)
        self.form.hide()
        self.complete.toggled.connect(self.form.setVisible)
        layout.addWidget(self.form, 1)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setAccessibleName("Model registry Technical Details")
        self.raw_registry = QPlainTextEdit()
        self.raw_registry.setReadOnly(True)
        self.raw_registry.setAccessibleName("Raw registry data")
        self.details_panel = QTabWidget()
        self.details_panel.addTab(self.details, "Technical Details")
        self.details_panel.addTab(self.raw_registry, "Raw registry data")
        self.details_panel.hide()
        self.details_button.toggled.connect(self.details_panel.setVisible)
        self.details_button.toggled.connect(self.show_raw_registry)
        self.details_panel.currentChanged.connect(self.show_raw_registry)
        layout.addWidget(self.details_panel, 1)
        layout.addStretch()

    def change_inclusion(self, section):
        if self._loading:
            return
        if section.mandatory:
            with QSignalBlocker(self.sections[section.title]):
                self.sections[section.title].setChecked(True)
            return
        self.edit()

    def edit_field(self, key):
        if self._loading:
            return
        if self.fields[key].text().strip():
            section = next(s for s in SECTIONS if key in s.fields)
            with QSignalBlocker(self.sections[section.title]):
                self.sections[section.title].setChecked(True)
        self.edit()

    def refresh_sections(self, metadata):
        included = selection(self._draft, metadata)
        for section in SECTIONS:
            box = self.sections[section.title]
            with QSignalBlocker(box):
                box.setChecked(included[section.section_id])
            status = completeness(section, self._draft["fields"], metadata)
            membership = "Included" if included[section.section_id] else "Optional · Excluded"
            self.section_status[section.title].setText(membership + " · " + status)

    def display_registry(self, metadata, technical):
        self.refresh_sections(metadata)
        for key, field in self.technical_fields.items():
            text = registry_section(metadata, key)
            if field.toPlainText() != text:
                field.setPlainText(text)
        text = registry_text(metadata, technical=True)
        if self.details.toPlainText() != text:
            self.details.setPlainText(text)
        self._technical = technical
        self.show_raw_registry()

    def show_raw_registry(self, *_):
        if (self._technical is None or not self.details_button.isChecked()
                or self.details_panel.currentWidget() is not self.raw_registry):
            return
        text = json.dumps(thaw_json(self._technical), indent=2, ensure_ascii=False)
        if self.raw_registry.toPlainText() != text:
            self.raw_registry.setPlainText(text)
