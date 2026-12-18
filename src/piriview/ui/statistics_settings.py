"""One grouped measurement selector shared by application Preferences."""
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QCheckBox, QPushButton, QGroupBox, QGridLayout, QScrollArea, QLabel, QSpinBox
from piriview.quantification.registry import definitions, DEFAULT_METRICS, validate_metric_selection
from piriview.ui.icons import set_button_icon


class StatisticsMetricSettings(QWidget):
    def __init__(self, selected, parent=None, *, decimals=2):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        precision = QHBoxLayout()
        precision.addWidget(QLabel('Result decimal places'))
        self.decimals = QSpinBox()
        self.decimals.setAccessibleName('Statistics result decimal places')
        self.decimals.setRange(0, 10)
        self.decimals.setValue(decimals)
        self.decimals.setToolTip('Display and clipboard only. Exports retain underlying precision.')
        precision.addWidget(self.decimals)
        precision.addStretch()
        layout.addLayout(precision)
        note = QLabel("Choose measurements for new calculations. Basic and Distribution are enabled by default. Geometry can take longer. Saved results keep their original selection; project presets override these defaults.")
        note.setWordWrap(True)
        layout.addWidget(note)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget(); groups = QVBoxLayout(body)
        self.fields = {}
        self.group_keys = {}
        for group_name, families in (("Basic", ("basic",)), ("Distribution", ("distribution",)), ("Geometry", ("geometry","dimensions")), ("CT", ("ct",)), ("PET", ("pet",)), ("Optional source range", ("filtered",))):
            group = QGroupBox(group_name)
            grid = QGridLayout(group)
            items = tuple(d for d in definitions() if d.family in families)
            self.group_keys[group_name] = tuple(d.metric_id for d in items)
            for index,d in enumerate(items):
                box = QCheckBox(d.label)
                box.setChecked(d.metric_id in selected)
                box.setToolTip(d.definition + ". Available scopes: " + ", ".join(d.scopes))
                self.fields[d.metric_id] = box
                grid.addWidget(box, index//2, index%2)
            controls = QHBoxLayout()
            for text, icon, enabled in (("Select group", "check", True), ("Clear group", "clear", False)):
                button = QPushButton(text); set_button_icon(button,icon)
                button.setToolTip(text + ": " + group_name)
                button.clicked.connect(lambda _=False, keys=self.group_keys[group_name], checked=enabled: self.set_group(keys,checked))
                controls.addWidget(button)
            grid.addLayout(controls,(len(items)+1)//2,0,1,2)
            groups.addWidget(group)
        scroll.setWidget(body); layout.addWidget(scroll)
        buttons = QHBoxLayout()
        for text, icon, callback in (("Select all", "check", lambda:self.set_group(self.fields,True)),
                                     ("Restore defaults", "reset", self.restore_defaults)):
            button=QPushButton(text); set_button_icon(button,icon); button.setToolTip(text+" in this preferences draft")
            button.clicked.connect(callback); buttons.addWidget(button)
        layout.addLayout(buttons)

    def set_group(self, keys, checked):
        for key in keys:
            self.fields[key].setChecked(checked)

    def restore_defaults(self):
        for key, box in self.fields.items():
            box.setChecked(key in DEFAULT_METRICS)

    def selection(self):
        return validate_metric_selection(tuple(key for key,box in self.fields.items() if box.isChecked()))
