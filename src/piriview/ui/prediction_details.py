"""Read-only individual segment history, available without an installed AI engine."""
import json
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout
from piriview.ui.icons import set_button_icon


def show_prediction_details(parent, item, label):
    from piriview.segmentation.details import segment_details
    details = segment_details(item, label)
    provenance = item.prediction_provenance if label.origin == 'ai_prediction' else None
    dialog = QDialog(parent)
    dialog.setWindowTitle('Segmentation details — ' + label.name)
    dialog.resize(800, 600)
    layout = QVBoxLayout(dialog)
    origins = {'unknown': 'Not recorded', 'manual': 'Manually created', 'imported': 'Imported',
               'derived': 'Derived from existing segments', 'ai_prediction': 'AI prediction'}
    lines = [f'{label.name} (label {label.value})', 'Origin: ' + origins[label.origin],
             'Created by: ' + label.created_by.display_name]
    if label.last_edited_by is not None:
        lines.append('Last edited by: ' + label.last_edited_by.display_name + ' — ' + label.last_edited_by.recorded_at)
    if provenance is not None:
        lines += ['Full original volume' if provenance.slice_index is None else f'Original axial slice {provenance.slice_index + 1} only',
                  'Prediction initiated by: ' + provenance.initiated_by.display_name,
                  'Accepted by: ' + provenance.accepted_by.display_name + ' — ' + provenance.accepted_by.recorded_at]
    else:
        lines.append(details['legacy_note'] or 'No AI prediction is attributed to this segment.')
    summary = QLabel('\n'.join(lines))
    summary.setTextFormat(Qt.TextFormat.PlainText)
    summary.setWordWrap(True)
    layout.addWidget(summary)
    text = QPlainTextEdit()
    text.setReadOnly(True)
    text.setAccessibleName('Selected segment provenance')
    text.setPlainText(json.dumps(details, indent=2, ensure_ascii=False))
    layout.addWidget(text)
    close = QPushButton('Close')
    set_button_icon(close, 'close')
    close.setToolTip('Close segmentation details')
    close.setAccessibleName('Close segmentation details')
    close.clicked.connect(dialog.accept)
    layout.addWidget(close)
    dialog.exec()
