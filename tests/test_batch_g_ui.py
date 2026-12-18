"""Dataset controls reuse Batch selection, dirty-save and lifecycle owners."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QMessageBox, QGroupBox
import pytest

from piriview.ai.contracts import TargetCompleteness
from piriview.batch.dataset import DatasetCaseSelection
from piriview.ui.batch_workspace import DatasetSnapshotDialog, NODE_ROLE
from piriview.ui.batch_datasets import DatasetVersionsDialog, provenance_text
from test_batch_ui import populate_batch
from test_import_ui import app, viewer
from test_segment_editing import stroke


def accept_selection(dialog):
    dialog.confirmed.setChecked(True); dialog._values = dialog.values()
    return QDialog.DialogCode.Accepted


def test_compact_tools_and_partial_selection_do_not_promote_whole_case(viewer, tmp_path, monkeypatch):
    cases = populate_batch(viewer, tmp_path); actions = viewer.batch_actions; actions.show(); w = actions.dialog
    assert not hasattr(w, 'instructions')
    assert not any(g.title() in ('Local review', 'Dataset preparation', 'Instructions') for g in w.findChildren(QGroupBox))
    for control in (w.geometry_audit_button, w.geometry_repair_button, w.export_files_button,
                    w.snapshot_button, w.package_button, w.open_snapshot_button):
        assert w.advanced_dialog.isAncestorOf(control)
        assert not control.isVisible()
    assert w.portable_button.text() == 'Create Dataset…'
    root = w.table.topLevelItem(0)
    mask = next(root.child(i) for i in range(root.childCount()) if root.child(i).data(0, NODE_ROLE) == 'segmentation')
    mask.setCheckState(0, Qt.CheckState.Checked)
    monkeypatch.setattr(DatasetSnapshotDialog, 'exec', accept_selection)
    _, _, chosen = w.collect_dataset_selection()
    assert len(chosen) == 1 and chosen[0].image_ids == ()
    assert chosen[0].segmentation_ids == (cases[0].segmentation_ids[0],)
    assert not w.selected_ids() and w.portable_button.isEnabled()


def test_unsaved_case_requires_save_or_cancel_before_dataset(viewer, app, tmp_path, monkeypatch):
    cases = populate_batch(viewer, tmp_path); actions = viewer.batch_actions; actions.show(); w = actions.dialog
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Discard)
    assert actions.start(cases[0].case_id)
    stroke(viewer.controller, [(1., 1.)]); app.processEvents()
    old = actions.batch.store.catalogue.case(cases[0].case_id).current.file_id
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Cancel)
    assert not w.prepare_dataset_session() and actions.batch.content_dirty()
    assert actions.batch.store.catalogue.case(cases[0].case_id).current.file_id == old
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Save)
    assert w.prepare_dataset_session() and not actions.batch.active
    assert actions.batch.store.catalogue.case(cases[0].case_id).current.file_id != old


def test_versions_dialog_publishes_clones_and_edits_draft(viewer, tmp_path, monkeypatch):
    cases = populate_batch(viewer, tmp_path); actions = viewer.batch_actions; actions.show(); w = actions.dialog
    selection = (DatasetCaseSelection(cases[0].case_id, TargetCompleteness.COMPLETE_NEGATIVE),)
    dataset = actions.batch.create_dataset(selection, tmp_path / 'UI.piridataset', 'ui', 'UI Dataset')
    dialog = DatasetVersionsDialog(w, dataset)
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Yes)
    try:
        assert dialog.tree.topLevelItem(0).child(0).text(0) == cases[0].name
        dialog.publish()
        assert dataset.open_version().snapshot.revision == 1
        dialog.tree.setCurrentItem(dialog.tree.topLevelItem(0)); dialog.clone()
        assert dataset.draft()
        child = dialog.tree.topLevelItem(1).child(0); dialog.tree.setCurrentItem(child)
        dialog.remove_cases(); assert not dataset.draft()['cases']
        dialog.discard(); assert dataset.draft() is None
        dialog.new_draft(); assert dataset.draft() is not None
        assert 'Review history' in provenance_text(dataset.open_version().snapshot, 0)
    finally:
        dialog.close(); dialog.deleteLater()
