"""Role-aware local team controls and reviewer/recovery user journeys."""
from uuid import uuid4
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox

from piriview.batch.models import Member, PendingInvitation
from piriview.batch.storage import BatchStore
from piriview.core.provenance import Attribution
from piriview.ui.batch_workspace import ProjectTeamDialog, CaseAssignmentDialog
from piriview.ui.main_window import MainWindow
from test_batch import register, setup_batch
from test_batch_permissions import ANNOTATOR, REVIEWER, team
from test_import_ui import app
from test_segment_editing import stroke


def test_team_and_assignment_dialogs_preserve_ids_and_single_roles(app, tmp_path):
    owner, cases = team(tmp_path)
    catalogue = owner.batch.store.catalogue
    dialog = ProjectTeamDialog(catalogue, (owner.current_user, ANNOTATOR, REVIEWER))
    assert dialog.users[0] == owner.current_user
    assert not dialog.choices[0].isEnabled()
    assert ANNOTATOR not in dialog.users  # remembered accounts are not project members
    assert dialog.members() == catalogue.members
    assignment = CaseAssignmentDialog(catalogue, (catalogue.cases[0],))
    assert assignment.assignments() == {'reviewer_id': REVIEWER.user_id}
    row = dialog.users.index(REVIEWER)
    dialog.choices[row].setCurrentIndex(dialog.choices[row].findData('administrator'))
    updated = dialog.members()
    owner.batch.store.update_members(updated)
    assert any(member.user == REVIEWER and member.roles == ('administrator',) for member in updated)
    assert owner.batch.store.catalogue.cases[0].reviewer_id == REVIEWER.user_id
    assignment.choice.setCurrentIndex(0)
    owner.batch.store.assign_cases((cases[0].case_id,), **assignment.assignments())
    assert owner.batch.store.catalogue.cases[0].reviewer_id is None
    dialog.deleteLater(); assignment.deleteLater()


def test_remove_selected_member_revokes_access_and_unassigns_case(app, tmp_path, monkeypatch):
    owner, cases = team(tmp_path)
    store = owner.batch.store
    original_checkpoint = store.catalogue.case(cases[0].case_id).current
    dialog = ProjectTeamDialog(store.catalogue, (owner.current_user, REVIEWER))
    dialog.table.selectRow(dialog.users.index(REVIEWER))
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.StandardButton.Cancel)
    dialog.remove_member()
    assert dialog.members() == (Member(REVIEWER, ('reviewer',)),)
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.StandardButton.Yes)
    dialog.remove_member()
    assert dialog.table.rowCount() == 1 and dialog.members() == ()
    assert store.catalogue.members == (Member(REVIEWER, ('reviewer',)),)  # Save is explicit
    store.update_members(dialog.members(), invitations=dialog.invitations())
    assert store.catalogue.members == ()
    assert store.catalogue.case(cases[0].case_id).reviewer_id is None
    assert store.catalogue.case(cases[0].case_id).current == original_checkpoint
    with pytest.raises(ValueError, match='permission denied'):
        BatchStore.open(store.path, user=REVIEWER)
    reopened = ProjectTeamDialog(store.catalogue, (owner.current_user, REVIEWER))
    assert reopened.users == (owner.current_user,) and reopened.table.rowCount() == 1
    dialog.deleteLater(); reopened.deleteLater()


def test_creator_is_permanent_team_entry_and_assignable_to_case(app, tmp_path):
    owner = setup_batch(tmp_path)
    case = register(owner, tmp_path, 0)
    store = owner.batch.store
    team_dialog = ProjectTeamDialog(store.catalogue, (owner.current_user,))
    assert team_dialog.users == (owner.current_user,)
    assert team_dialog.choices[0].currentData() == 'administrator'
    assert not team_dialog.choices[0].isEnabled()
    team_dialog.table.selectRow(0)
    assert not team_dialog.remove_member_button.isEnabled()
    team_dialog.remove_member()
    assert team_dialog.users == (owner.current_user,) and team_dialog.members() == ()
    assignment = CaseAssignmentDialog(store.catalogue, (case,))
    assignment.choice.setCurrentIndex(assignment.choice.findData(owner.current_user.user_id))
    store.assign_cases((case.case_id,), **assignment.assignments())
    assert store.catalogue.case(case.case_id).reviewer_id == owner.current_user.user_id
    reopened = CaseAssignmentDialog(store.catalogue, (store.catalogue.case(case.case_id),))
    assert reopened.choice.currentData() == owner.current_user.user_id
    team_dialog.close(); assignment.close(); reopened.close()


def test_pending_assignment_is_visible_and_filterable_without_access(app, tmp_path):
    owner = setup_batch(tmp_path)
    case = register(owner, tmp_path, 0)
    store = owner.batch.store
    invitation = PendingInvitation(uuid4().hex, 'future@example.org', 'reviewer',
        Attribution.capture(owner.current_user))
    store.update_members((), invitations=(invitation,))
    store.assign_cases((case.case_id,), pending_invitation_id=invitation.invitation_id)
    window = MainWindow(user=owner.current_user)
    try:
        window.controller.batch.attach(BatchStore.open(store.path, user=owner.current_user))
        window.batch_actions.show()
        workspace = window.batch_actions.dialog
        app.processEvents()
        row = workspace.table.topLevelItem(0)
        assert row.text(5) == 'future@example.org (invited)'
        index = workspace.reviewer_filter.findData('invitation:' + invitation.invitation_id)
        assert index >= 0
        workspace.reviewer_filter.setCurrentIndex(index)
        assert not row.isHidden()
    finally:
        window.controller.batch.end()
        window.controller.batch.detach()
        window.close(); window.deleteLater()


def test_reviewer_can_inspect_finalized_case_without_saving_navigation(app, tmp_path, monkeypatch):
    owner, cases = team(tmp_path)
    owner.batch.store.review_case(cases[0].case_id, 'finalized', owner.current_user)
    window = MainWindow(user=REVIEWER)
    try:
        window.controller.batch.attach(BatchStore.open(owner.batch.store.path, user=REVIEWER))
        actions = window.batch_actions
        actions.show()
        app.processEvents()
        assert actions.dialog.table.columnCount() == 5
        actions.dialog.table.selectRow(0)
        actions.dialog.table.topLevelItem(0).setCheckState(0, Qt.CheckState.Checked)
        assert not hasattr(actions.dialog, 'team_button')
        assert not actions.dialog.assign_button.isEnabled()
        assert not actions.dialog.ready_button.isEnabled()
        assert not actions.dialog.approve_button.isEnabled()
        assert not actions.dialog.changes_button.isVisible()
        assert actions.dialog.portable_button.isEnabled()
        assert actions.start(cases[0].case_id)
        cp = actions.batch.store.catalogue.cases[0].current
        index = window.navigation.state(0).slice_index
        window.controller.set_slice(0, (index + 1) % 3)
        actions.refresh_bar()
        assert not actions.finalize_button.isEnabled()
        assert 'inspection copy' in actions.position.text()
        warnings = []
        monkeypatch.setattr(actions, 'warn', lambda error: warnings.append(str(error)))
        assert not actions.dialog.review('ready', (cases[0].case_id,))
        assert warnings and 'Cannot mark as ready' in warnings[-1]
        assert actions.batch.store.catalogue.cases[0].current == cp
        assert actions.return_to_manager()
        assert len(actions.batch.store.catalogue.cases[0].checkpoints) == 1
    finally:
        window.controller.batch.end()
        window.controller.batch.detach()
        window.close(); window.deleteLater()


def test_recovery_requires_explicit_discard_and_reloads_conflicting_catalogue(app, tmp_path, monkeypatch):
    owner = setup_batch(tmp_path)
    case = register(owner, tmp_path, 0)
    window = MainWindow(user=owner.current_user)
    try:
        window.controller.batch.attach(owner.batch.store)
        actions = window.batch_actions
        actions.show()
        assert actions.start(case.case_id)
        stroke(window.controller, [(1., 1.)])
        assert actions.batch.content_dirty()
        concurrent = BatchStore.open(owner.batch.store.path, user=owner.current_user)
        concurrent.update_case(case.case_id, name='Updated in other session', patient_id=case.patient_id)
        before = concurrent.path.read_bytes()
        warnings = []
        monkeypatch.setattr(actions, 'warn', lambda error: warnings.append(str(error)))
        assert not actions.save()
        assert 'another process' in warnings[-1]
        monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Cancel)
        actions.discard_active()
        assert actions.batch.active and actions.batch.content_dirty()
        monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Discard)
        actions.discard_active()
        assert not actions.batch.active
        assert actions.batch.store.catalogue.cases[0].name == 'Updated in other session'
        assert concurrent.path.read_bytes() == before
        assert not window.controller.segmentation.maps()
    finally:
        window.controller.batch.end()
        window.controller.batch.detach()
        window.close(); window.deleteLater()
