"""Portable header actions, dirty-review guard and real UI transfer routing."""
from pathlib import Path
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox
import pytest

from piriview.batch.models import Member
from piriview.batch.storage import BatchStore
from piriview.core.provenance import UserIdentity
from piriview.ui import batch_workspace as ui
from test_import_ui import app, viewer
from test_batch_ui import populate_batch
from test_segment_editing import stroke


def test_header_actions_and_admin_boundary(viewer, tmp_path):
    actions = viewer.batch_actions; actions.show(); w = actions.dialog
    assert not w.export_project_action.isEnabled()
    assert w.import_project_action.isEnabled()
    header = w.layout().itemAt(0).layout()
    assert header.indexOf(w.project_portable_button) == header.indexOf(w.open_button) + 1
    assert w.project_portable_button.accessibleName() == 'Portable Batch project'
    cases = populate_batch(viewer, tmp_path); w.refresh()
    assert w.export_project_action.isEnabled()
    store = actions.batch.store
    reviewer = UserIdentity('local:reviewer', 'Reviewer')
    store.update_members((Member(reviewer, ('reviewer',)),))
    store.assign_cases((cases[0].case_id,), reviewer_id=reviewer.user_id)
    actions.batch.store = BatchStore.open(store.path, user=reviewer); w.refresh()
    assert not w.export_project_action.isEnabled()


def test_dirty_export_cancel_never_saves_or_publishes(viewer, app, tmp_path, monkeypatch):
    cases = populate_batch(viewer, tmp_path); actions = viewer.batch_actions; actions.show(); w = actions.dialog
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.StandardButton.Discard)
    assert actions.start(cases[0].case_id)
    stroke(viewer.controller, [(1., 1.)]); app.processEvents()
    before = actions.batch.store.path.read_bytes()
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.StandardButton.Cancel)
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a: pytest.fail('Asked for destination before dirty guard'))
    w.export_portable_project()
    assert actions.batch.content_dirty() and actions.batch.store.path.read_bytes() == before
    with pytest.raises(ValueError, match='Save and End Batch'):
        actions.batch.export_portable_project(tmp_path / 'forbidden.piribatchproject')


def test_ui_export_import_and_open_with_originals_absent(viewer, tmp_path, monkeypatch):
    cases = populate_batch(viewer, tmp_path); actions = viewer.batch_actions; actions.show(); w = actions.dialog
    package = tmp_path / 'UI.piribatchproject'; destination = tmp_path / 'Recipient.piribatch'
    saves = iter((str(package), str(destination)))
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a: (next(saves), ''))
    monkeypatch.setattr(QFileDialog, 'getExistingDirectory', lambda *a: str(package))
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(ui, 'run_batch_task', lambda parent, message, fn: fn(None))
    monkeypatch.setattr(actions, 'warn', lambda error: pytest.fail(str(error)))
    w.export_portable_project()
    assert package.is_dir()
    for case in cases:
        doc, _ = actions.batch.store.read_case(case.case_id)
        for source in doc.sources:
            path = Path(source.path)
            if path.exists(): path.rename(path.with_name(path.name + '.hidden'))
    w.import_portable_project()
    assert actions.batch.store.path == destination
    assert w.export_project_action.isEnabled()
    assert not actions.batch.store.read_case(cases[0].case_id)[1].resolve()
    assert actions.start(cases[0].case_id)


def test_user_matching_requires_choices_and_rejects_role_conflicts(viewer, tmp_path):
    cases = populate_batch(viewer, tmp_path)
    store = viewer.batch_actions.batch.store
    source = UserIdentity('local:exported-reviewer', 'Same name')
    source_admin = UserIdentity('local:exported-admin', 'Administrator')
    target = UserIdentity('local:receiving-reviewer', 'Same name')
    owner = viewer.controller.current_user
    store.update_members((Member(source, ('reviewer',)), Member(source_admin, ('administrator',))))
    store.assign_cases((cases[0].case_id,), reviewer_id=source.user_id)
    dialog = ui.PortableProjectUsersDialog(store.catalogue, owner, (owner, target))
    try:
        assert dialog.table.item(0, 2).text() == '1'
        assert all(choice.currentData() == '' for choice in dialog.choices)
        assert dialog.choices[0].findData(owner.user_id) == -1
        with pytest.raises(ValueError, match='every exported user'):
            dialog.user_mapping()
        for choice in dialog.choices:
            choice.setCurrentIndex(choice.findData(target.user_id))
        with pytest.raises(ValueError, match='both Administrator and Reviewer'):
            dialog.user_mapping()
        dialog.choices[1].setCurrentIndex(dialog.choices[1].findData(None))
        assert dialog.user_mapping() == {source.user_id: target.user_id, source_admin.user_id: None}
    finally:
        dialog.deleteLater()


@pytest.mark.parametrize('cancel_matching', (False, True))
def test_ui_import_applies_matches_or_cancels_before_closing_session(viewer, tmp_path, monkeypatch, cancel_matching):
    cases = populate_batch(viewer, tmp_path)
    actions = viewer.batch_actions; actions.show(); w = actions.dialog
    source = UserIdentity('local:exported-reviewer', 'Reviewer')
    target = UserIdentity('local:receiving-reviewer', 'Reviewer')
    store = actions.batch.store
    store.update_members((Member(source, ('reviewer',)),))
    store.assign_cases((cases[0].case_id,), reviewer_id=source.user_id)
    package = tmp_path / 'Assigned.piribatchproject'
    destination = tmp_path / 'AssignedLocal.piribatch'
    actions.batch.export_portable_project(package)
    monkeypatch.setattr(viewer, 'local_profiles', lambda: (viewer.controller.current_user, target))
    monkeypatch.setattr(QFileDialog, 'getExistingDirectory', lambda *a: str(package))
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(ui, 'run_batch_task', lambda parent, message, fn: fn(None))
    monkeypatch.setattr(actions, 'warn', lambda error: pytest.fail(str(error)))

    def match_users(dialog):
        assert dialog.choices[0].currentData() == ''
        if cancel_matching:
            return QDialog.DialogCode.Rejected
        dialog.choices[0].setCurrentIndex(dialog.choices[0].findData(target.user_id))
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(ui.PortableProjectUsersDialog, 'exec', match_users)
    close_session = actions.close_session
    if cancel_matching:
        monkeypatch.setattr(actions, 'close_session', lambda: pytest.fail('Closed session after Cancel'))
        monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a: pytest.fail('Asked for destination after Cancel'))
    else:
        monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a: (str(destination), ''))
    try:
        w.import_portable_project()
    finally:
        if cancel_matching:
            monkeypatch.setattr(actions, 'close_session', close_session)
    if cancel_matching:
        assert actions.batch.store is store
        assert not destination.exists()
    else:
        assert actions.batch.store.path == destination
        assert actions.batch.store.catalogue.case(cases[0].case_id).reviewer_id == target.user_id
        assert actions.batch.store.catalogue.members == (Member(target, ('reviewer',)),)
        assert not actions.batch.store.permits('read', user=source)
