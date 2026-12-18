"""ASSIGN-C compact returns, lineage and atomic Administrator gathering."""
from dataclasses import asdict, replace
from hashlib import sha256
import json
from uuid import uuid4
import zipfile

import pytest

from piriview.batch.assignment_gather import gather_return, review_return
from piriview.batch.assignment_handout import export_handout, open_handout
from piriview.batch.assignment_return import inspect_return, prepare_return
from piriview.batch.assignment_handout import _json
from piriview.batch.models import CaseFieldDefinition, Member, decode, encode
from piriview.batch.portable_project import export_project, import_project
from piriview.core.provenance import Attribution, UserIdentity
from piriview.ui.assignment_workspace import AssignmentWorkspaceDialog
from piriview.ui.main_window import MainWindow
from piriview.ui.batch_assignments import AssignmentManagementWindow, ReturnedAssignmentDialog
from piriview.ui.icons import symbol_icon
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QFormLayout, QLabel
from shiboken6 import isValid
from test_assign_b import assigned


def review_setup(tmp_path, *, count=1):
    store, cases, reviewer = assigned(tmp_path, count)
    handout = export_handout(store, ('account', reviewer.user_id),
                             tmp_path / 'Handout.piriassignment',
                             {'Manual segments': 'editable'})
    workspace = open_handout(handout.path, reviewer)
    return store, cases, reviewer, workspace


def test_reviewer_field_focus_loss_save_keeps_editor_alive_without_displayed_series(tmp_path):
    QApplication.instance() or QApplication([])
    store, cases, reviewer = assigned(tmp_path, 1)
    field = CaseFieldDefinition(uuid4().hex, 'Age', 'scalar', 'years')
    store.update_definition(replace(store.catalogue.definition, case_fields=(field,)))
    handout = export_handout(store, ('account', reviewer.user_id),
                             tmp_path / 'Field-focus.piriassignment', {})
    workspace = open_handout(handout.path, reviewer)
    window = MainWindow(user=reviewer)
    dialog = AssignmentWorkspaceDialog(window, workspace)
    window.assignment_dialog = dialog
    window.tool_palettes.set_assignment_active(True)
    try:
        window.show()
        dialog.open_case()
        QApplication.processEvents()
        assert all(window.controller.navigation.context(i) is None for i in range(4))
        palette = window.assignment_palette
        control = palette.field_form.itemAt(0, QFormLayout.ItemRole.FieldRole).widget()
        control.setFocus()
        control.setText('63')
        alive_at_edit_completion = []
        control.editingFinished.connect(lambda: alive_at_edit_completion.append(isValid(control)))
        control.editingFinished.emit()
        assert alive_at_edit_completion == [True]
        QTest.mouseClick(palette.save_button, Qt.MouseButton.LeftButton)
        QApplication.processEvents()
        assert workspace.index['work'][cases[0].case_id]['fields'][0]['value'] == 63.0
    finally:
        dialog.opened_stamp = window.controller.segmentation.revision
        dialog._original_fields = list(dialog.fields or [])
        dialog.close(); window.close()


def test_ready_only_compact_return_and_single_publish_gather(tmp_path):
    store, cases, reviewer, workspace = review_setup(tmp_path)
    cid = cases[0].case_id
    with pytest.raises(ValueError, match='Ready'):
        prepare_return(workspace, (cid,), tmp_path / 'Early.piriassignment')
    doc, _ = workspace.case_document(cid)
    copy = doc.masks[0]
    new = replace(copy, segmentation_id='seg:manual:independent', name='Lesion assessment')
    workspace.save_case(cid, replace(doc, masks=(*doc.masks, new)),
                        new_comments=('Reviewer finding',))
    workspace.mark_ready(cid)
    result = prepare_return(workspace, (cid,), tmp_path / 'Return-1.piriassignment')
    assert inspect_return(result.path).manifest['mode'] == 'return'
    with zipfile.ZipFile(result.path) as archive:
        assert archive.namelist() == [f'cases/{cid}.piriview', 'manifest.json']
        assert not any(name.startswith('sources/') for name in archive.namelist())
    review = review_return(store, result.path)
    assert len(review.cases[0].document.masks) == 2
    before = store.catalogue.revision
    gather_return(store, result.path, expected_digest=store.digest)
    assert store.catalogue.revision == before + 1
    gathered, _ = store.read_case(cid)
    assert len(gathered.masks) == 3
    assert len({m.segmentation_id for m in gathered.masks}) == 3
    assert store.catalogue.case(cid).comments[-1].body == 'Reviewer finding'
    assert len(store.catalogue.gathers) == 2
    assert store.catalogue.case(cid).workflow_state == 'saved'
    gather_return(store, result.path)
    assert store.catalogue.revision == before + 1


def test_portable_project_retains_assignment_and_gather_history(tmp_path):
    store, cases, reviewer, workspace = review_setup(tmp_path)
    cid = cases[0].case_id
    document, _ = workspace.case_document(cid)
    workspace.save_case(cid, document)
    workspace.mark_ready(cid)
    returned = prepare_return(workspace, (cid,), tmp_path / 'Portable-return.piriassignment')
    gather_return(store, returned.path)
    old_assignment = store.catalogue.assignment_for('account', reviewer.user_id)
    portable = export_project(store, tmp_path / 'Portable.piribatchproject', store.user)
    receiving_owner = UserIdentity(str(uuid4()), 'Receiving owner')
    imported = import_project(portable.root, tmp_path / 'Received.piribatch', receiving_owner,
        user_mapping={reviewer.user_id: reviewer.user_id}, local_profiles=(reviewer,))
    assert imported.catalogue.assignment_for('account', reviewer.user_id) == old_assignment
    assert imported.catalogue.gathers == store.catalogue.gathers
    assert imported.catalogue.return_receipts == store.catalogue.return_receipts
    assert imported.catalogue.case(cid).current == store.catalogue.case(cid).current
    gathered, resolver = imported.read_case(cid)
    assert not resolver.unresolved() and len(gathered.masks) == 2


@pytest.mark.parametrize('fail_at', ('second_segmentation', 'publish', 'concurrent', 'comment'))
def test_gather_failure_keeps_case_and_catalogue_unchanged(tmp_path, fail_at):
    store, cases, reviewer, workspace = review_setup(tmp_path)
    cid = cases[0].case_id
    doc, _ = workspace.case_document(cid)
    extra = replace(doc.masks[0], segmentation_id='seg:manual:extra', name='Extra')
    workspace.save_case(cid, replace(doc, masks=(*doc.masks, extra)), new_comments=('Note',))
    workspace.mark_ready(cid)
    result = prepare_return(workspace, (cid,), tmp_path / 'Return.piriassignment')
    old_digest, old_case = store.digest, store.catalogue.case(cid)
    with pytest.raises(ValueError, match='Injected'):
        gather_return(store, result.path, fail_at=fail_at)
    assert store.digest == old_digest and store.catalogue.case(cid) == old_case
    assert not store.catalogue.gathers and not store.catalogue.return_receipts


def test_newer_revision_update_keep_both_and_reviewer_deletion_is_non_destructive(tmp_path):
    store, cases, reviewer, workspace = review_setup(tmp_path)
    cid = cases[0].case_id
    first, _ = workspace.case_document(cid)
    workspace.save_case(cid, first)
    workspace.mark_ready(cid)
    one = prepare_return(workspace, (cid,), tmp_path / 'One.piriassignment')
    gather_return(store, one.path)
    target = store.catalogue.gathers[-1].target_mask_id
    assert store.catalogue.gathers[-1].return_revision == 1
    current, _ = workspace.case_document(cid)
    edited = replace(current.masks[0], name='Updated Lung')
    workspace.save_case(cid, replace(current, masks=(edited,)))
    workspace.mark_ready(cid)
    two = prepare_return(workspace, (cid,), tmp_path / 'Two.piriassignment')
    assert two.manifest['cases'][0]['return_revision'] == 2
    gather_return(store, two.path)
    current_main, _ = store.read_case(cid)
    assert next(m for m in current_main.masks if m.segmentation_id == target).name.endswith('Updated Lung')
    assert store.catalogue.gathers[-1].action == 'update'
    assert len(store.catalogue.case(cid).checkpoints) >= 3
    workspace.save_case(cid, replace(current, masks=(replace(edited, name='Another'),)))
    workspace.mark_ready(cid)
    three = prepare_return(workspace, (cid,), tmp_path / 'Three.piriassignment')
    gather_return(store, three.path, mask_choices={(cid, edited.segmentation_id): 'keep_both'})
    visible, _ = store.read_case(cid)
    assert len(visible.masks) == 3 and store.catalogue.gathers[-1].target_mask_id != target
    workspace.save_case(cid, replace(current, masks=()))
    workspace.mark_ready(cid)
    four = prepare_return(workspace, (cid,), tmp_path / 'Four.piriassignment')
    gather_return(store, four.path)
    after, _ = store.read_case(cid)
    assert {m.segmentation_id for m in after.masks} == {m.segmentation_id for m in visible.masks}
    before = store.digest
    gather_return(store, one.path)
    assert store.digest == before  # exact historical replay is idempotent
    assert decode(encode(store.catalogue)) == store.catalogue


def test_selective_gather_and_second_reviewer_stay_independent(tmp_path):
    store, cases, anna, workspace = review_setup(tmp_path)
    cid = cases[0].case_id
    doc, _ = workspace.case_document(cid)
    added = replace(doc.masks[0], segmentation_id='seg:manual:anna', name='Lesion')
    workspace.save_case(cid, replace(doc, masks=(*doc.masks, added)))
    workspace.mark_ready(cid)
    first = prepare_return(workspace, (cid,), tmp_path / 'Anna.piriassignment')
    gather_return(store, first.path, mask_choices={(cid, added.segmentation_id): 'skip'})
    visible, _ = store.read_case(cid)
    assert len(visible.masks) == 2
    john = type(anna)(str(uuid4()), 'John')
    store.update_members((Member(anna, ('reviewer',)), Member(john, ('reviewer',))))
    store.allocate_cases((cid,), (('account', john.user_id),))
    handout = export_handout(store, ('account', john.user_id),
                             tmp_path / 'John-handout.piriassignment', {'Manual segments': 'editable'})
    second_workspace = open_handout(handout.path, john)
    second, _ = second_workspace.case_document(cid)
    second_workspace.save_case(cid, second)
    second_workspace.mark_ready(cid)
    returned = prepare_return(second_workspace, (cid,), tmp_path / 'John.piriassignment')
    gather_return(store, returned.path)
    current, _ = store.read_case(cid)
    assert len(current.masks) == 3
    assert {g.reviewer_id for g in store.catalogue.gathers} == {anna.user_id, john.user_id}
    assert len({g.target_mask_id for g in store.catalogue.gathers}) == 2


def test_field_three_way_conflict_requires_explicit_decision_and_rollback(tmp_path):
    store, cases, reviewer = assigned(tmp_path, 1)
    cid = cases[0].case_id
    field = CaseFieldDefinition(uuid4().hex, 'Diagnosis', 'category',
                                categories=('Unknown', 'Malignant', 'Benign'))
    store.update_definition(replace(store.catalogue.definition, case_fields=(field,)))
    first = store.catalogue.case(cid)
    store.set_case_fields(cid, {field.field_id: 'Unknown'}, user=store.user,
                          expected_checkpoint=first.current.file_id)
    handout = export_handout(store, ('account', reviewer.user_id),
                             tmp_path / 'Fields.piriassignment', {})
    workspace = open_handout(handout.path, reviewer)
    doc, _ = workspace.case_document(cid)
    workspace.save_case(cid, doc, fields=[dict(field_id=field.field_id, value='Malignant',
        recorded_by=asdict(Attribution.capture(reviewer)))])
    workspace.mark_ready(cid)
    returned = prepare_return(workspace, (cid,), tmp_path / 'Fields-return.piriassignment')
    old = store.catalogue.case(cid)
    store.set_case_fields(cid, {field.field_id: 'Benign'}, user=store.user,
                          expected_checkpoint=old.current.file_id)
    assert review_return(store, returned.path).cases[0].conflicts == (field.field_id,)
    digest = store.digest
    with pytest.raises(ValueError, match='Resolve'):
        gather_return(store, returned.path)
    with pytest.raises(ValueError, match='Injected'):
        gather_return(store, returned.path, field_choices={(cid, field.field_id): 'reviewer'},
                      fail_at='field')
    assert store.digest == digest
    gather_return(store, returned.path, field_choices={(cid, field.field_id): 'current'})
    assert store.catalogue.case(cid).current.fields[0].value == 'Benign'


def test_newer_return_does_not_conflict_with_already_gathered_field(tmp_path):
    store, cases, reviewer = assigned(tmp_path, 1)
    cid = cases[0].case_id
    field = CaseFieldDefinition(uuid4().hex, 'Cancer', 'category', categories=('Yes', 'No'))
    store.update_definition(replace(store.catalogue.definition, case_fields=(field,)))
    prior = store.catalogue.case(cid)
    store.set_case_fields(cid, {field.field_id: 'Yes'}, user=store.user,
                          expected_checkpoint=prior.current.file_id)
    handout = export_handout(store, ('account', reviewer.user_id),
                             tmp_path / 'Field-handout.piriassignment', {})
    workspace = open_handout(handout.path, reviewer)
    doc, _ = workspace.case_document(cid)
    workspace.save_case(cid, doc, fields=[dict(field_id=field.field_id, value='No',
        recorded_by=asdict(Attribution.capture(reviewer)))])
    workspace.mark_ready(cid)
    first = prepare_return(workspace, (cid,), tmp_path / 'Field-return-1.piriassignment')
    gather_return(store, first.path)
    original = store.catalogue.case(cid).current.fields[0]
    assert original.value == 'No' and original.recorded_by.user_id == reviewer.user_id

    doc, _ = workspace.case_document(cid)
    workspace.save_case(cid, doc)
    workspace.mark_ready(cid)
    second = prepare_return(workspace, (cid,), tmp_path / 'Field-return-2.piriassignment')
    review = review_return(store, second.path)
    assert review.cases[0].latest == 1 and review.cases[0].conflicts == ()
    gather_return(store, second.path)
    assert store.catalogue.case(cid).current.fields[0] == original
    assert [receipt.revision for receipt in store.catalogue.return_receipts] == [1, 2]


def test_palette_uses_one_viewer_and_shared_fields_and_save(tmp_path):
    QApplication.instance() or QApplication([])
    store, cases, reviewer = assigned(tmp_path, 1)
    field = CaseFieldDefinition(uuid4().hex, 'Score', 'scalar', 'mm')
    store.update_definition(replace(store.catalogue.definition, case_fields=(field,)))
    handout = export_handout(store, ('account', reviewer.user_id),
                             tmp_path / 'Palette.piriassignment', {})
    workspace = open_handout(handout.path, reviewer)
    window = MainWindow(user=reviewer)
    dialog = AssignmentWorkspaceDialog(window, workspace)
    window.assignment_dialog = dialog
    window.tool_palettes.set_assignment_active(True)
    try:
        dialog.open_case()
        palette = window.assignment_palette
        assert palette.session is dialog and not palette.field_group.isHidden()
        assert palette.cases.count() == 1 and palette.state.text().endswith('Saved')
        group = dialog.cases.topLevelItem(0).child(0)
        assert group.text(0) == 'Case Fields' and group.child(0).text(0) == 'Score: Unset'
        control = palette.field_form.itemAt(0, QFormLayout.ItemRole.FieldRole).widget()
        control.setText('4.5'); control.editingFinished.emit()
        assert dialog.fields[0]['value'] == 4.5
        assert palette.state.text().endswith('Unsaved')
        assert 'Score: 4.5 mm' in dialog.cases.topLevelItem(0).child(0).child(0).text(0)
        assert palette.mark_ready()
        assert workspace.ready_case_ids() == (cases[0].case_id,)
        assert palette.state.text().endswith('Ready')
        control = palette.field_form.itemAt(0, QFormLayout.ItemRole.FieldRole).widget()
        control.setText('5.25'); control.editingFinished.emit()
        assert workspace.ready_case_ids() == () and palette.state.text().endswith('Unsaved')
        assert not symbol_icon('assignment').isNull()
        assert palette.save()
        palette.return_to_workspace()
        assert dialog.isVisible()
        assert palette.session is dialog
    finally:
        dialog.opened_stamp = window.controller.segmentation.revision
        dialog._original_fields = list(dialog.fields or [])
        dialog.close(); window.close()


def test_palette_navigation_uses_same_case_owner_and_ready_failure(tmp_path):
    QApplication.instance() or QApplication([])
    store, cases, reviewer = assigned(tmp_path, 2)
    store.allocate_cases((cases[1].case_id,), (('account', reviewer.user_id),))
    handout = export_handout(store, ('account', reviewer.user_id),
                             tmp_path / 'Two-cases.piriassignment', {})
    workspace = open_handout(handout.path, reviewer)
    window = MainWindow(user=reviewer)
    dialog = AssignmentWorkspaceDialog(window, workspace)
    window.assignment_dialog = dialog
    window.tool_palettes.set_assignment_active(True)
    try:
        window.showMaximized()
        QApplication.processEvents()
        assert window.isMaximized()
        dialog.open_case()
        QApplication.processEvents()
        assert window.isMaximized()
        palette = window.assignment_palette
        first = dialog.case_id
        palette.next.click()
        QApplication.processEvents()
        assert window.isMaximized()
        assert dialog.case_id == cases[1].case_id and dialog.case_id != first
        assert palette.cases.currentRow() == 1
        palette.previous.click()
        QApplication.processEvents()
        assert window.isMaximized()
        assert dialog.case_id == first
        original_save = dialog.save
        dialog.save = lambda: False
        assert not palette.mark_ready() and workspace.ready_case_ids() == ()
        dialog.save = original_save
    finally:
        dialog.opened_stamp = window.controller.segmentation.revision
        dialog.close(); window.close()


def _rewrite_package(source, destination, change):
    with zipfile.ZipFile(source) as old, zipfile.ZipFile(destination, 'w') as new:
        for info in old.infolist():
            name, payload = info.filename, old.read(info.filename)
            name, payload = change(name, payload)
            new.writestr(name, payload)


def test_return_package_rejects_unsafe_members_and_authoritative_source_mismatch(tmp_path):
    store, cases, reviewer, workspace = review_setup(tmp_path)
    cid = cases[0].case_id
    doc, _ = workspace.case_document(cid)
    workspace.save_case(cid, doc); workspace.mark_ready(cid)
    result = prepare_return(workspace, (cid,), tmp_path / 'Valid.piriassignment')
    traversal = tmp_path / 'Traversal.piriassignment'
    _rewrite_package(result.path, traversal,
        lambda name, raw: ('../escape.piriview', raw) if name.startswith('cases/') else (name, raw))
    with pytest.raises(ValueError, match='unsafe path'):
        inspect_return(traversal)
    tampered = tmp_path / 'Tampered.piriassignment'
    _rewrite_package(result.path, tampered,
        lambda name, raw: (name, raw + b'changed') if name.startswith('cases/') else (name, raw))
    with pytest.raises(ValueError, match='size changed'):
        inspect_return(tampered)
    wrong_source = tmp_path / 'Wrong-source.piriassignment'
    def change(name, raw):
        if name == 'manifest.json':
            m = json.loads(raw)
            m['cases'][0]['sources'][0]['sha256'] = '0' * 64
            m.pop('manifest_sha256')
            m['manifest_sha256'] = sha256(_json(m)).hexdigest()
            return name, _json(m)
        return name, raw
    _rewrite_package(result.path, wrong_source, change)
    assert inspect_return(wrong_source)
    with pytest.raises(ValueError, match='source image identity'):
        review_return(store, wrong_source)


def test_administrator_return_dialog_shows_selection_and_conflict(tmp_path):
    QApplication.instance() or QApplication([])
    store, cases, reviewer, workspace = review_setup(tmp_path)
    cid = cases[0].case_id
    doc, _ = workspace.case_document(cid)
    workspace.save_case(cid, doc); workspace.mark_ready(cid)
    result = prepare_return(workspace, (cid,), tmp_path / 'UI-return.piriassignment')
    manager = AssignmentManagementWindow(store)
    try:
        assert not manager.import_return_button.icon().isNull()
        review = replace(review_return(store, result.path), reviewer_name='<b>Reviewer</b>')
        dialog = ReturnedAssignmentDialog(review, manager)
        title = dialog.findChild(QLabel)
        assert title.textFormat() == Qt.TextFormat.PlainText
        assert '<b>Reviewer</b>' in title.text()
        masks, fields = dialog.decisions()
        assert masks[(cid, doc.masks[0].segmentation_id)] == 'new'
        dialog._all(True)
        masks, _ = dialog.decisions()
        assert masks[(cid, doc.masks[0].segmentation_id)] == 'skip'
    finally:
        manager.close()


def test_newer_return_dialog_skips_masks_not_gathered_before(tmp_path):
    QApplication.instance() or QApplication([])
    store, cases, reviewer, workspace = review_setup(tmp_path)
    cid = cases[0].case_id
    doc, _ = workspace.case_document(cid)
    skipped = doc.masks[0]
    gathered = replace(skipped, segmentation_id='seg:manual:independent', name='Independent')
    updated = replace(doc, masks=(*doc.masks, gathered))
    workspace.save_case(cid, updated)
    workspace.mark_ready(cid)
    first = prepare_return(workspace, (cid,), tmp_path / 'First.piriassignment')
    gather_return(store, first.path, mask_choices={
        (cid, skipped.segmentation_id): 'skip',
        (cid, gathered.segmentation_id): 'new'})
    workspace.save_case(cid, updated)
    workspace.mark_ready(cid)
    second = prepare_return(workspace, (cid,), tmp_path / 'Second.piriassignment')
    manager = AssignmentManagementWindow(store)
    try:
        dialog = ReturnedAssignmentDialog(review_return(store, second.path), manager)
        masks, fields = dialog.decisions()
        assert masks[(cid, skipped.segmentation_id)] == 'skip'
        assert masks[(cid, gathered.segmentation_id)] == 'update'
        before = len(store.read_case(cid)[0].masks)
        gather_return(store, second.path, mask_choices=masks, field_choices=fields)
        assert len(store.read_case(cid)[0].masks) == before
    finally:
        manager.close()


def test_newer_return_service_does_not_gather_earlier_skipped_mask_by_default(tmp_path):
    store, cases, reviewer, workspace = review_setup(tmp_path)
    cid = cases[0].case_id
    doc, _ = workspace.case_document(cid)
    workspace.save_case(cid, doc)
    workspace.mark_ready(cid)
    first = prepare_return(workspace, (cid,), tmp_path / 'Skipped-1.piriassignment')
    gather_return(store, first.path, mask_choices={(cid, doc.masks[0].segmentation_id): 'skip'})
    before = tuple(m.segmentation_id for m in store.read_case(cid)[0].masks)
    workspace.save_case(cid, doc)
    workspace.mark_ready(cid)
    second = prepare_return(workspace, (cid,), tmp_path / 'Skipped-2.piriassignment')
    gather_return(store, second.path)
    assert tuple(m.segmentation_id for m in store.read_case(cid)[0].masks) == before
    assert not store.catalogue.gathers
    assert [r.revision for r in store.catalogue.return_receipts] == [1, 2]


def test_reference_only_is_excluded_and_return_does_not_lock_reviewer(tmp_path):
    store, cases, reviewer = assigned(tmp_path, 1)
    handout = export_handout(store, ('account', reviewer.user_id),
                             tmp_path / 'Reference-handout.piriassignment',
                             {'Manual segments': 'reference'})
    workspace = open_handout(handout.path, reviewer)
    cid = cases[0].case_id
    document, _ = workspace.case_document(cid)
    workspace.save_case(cid, document)
    workspace.mark_ready(cid)
    result = prepare_return(workspace, (cid,), tmp_path / 'Reference-return.piriassignment')
    assert result.manifest['cases'][0]['mask_ids'] == []
    assert not review_return(store, result.path).cases[0].document.masks
    workspace.save_case(cid, document, new_comments=('After return',))
    assert workspace.case_state(cid) == 'saved' and workspace.ready_case_ids() == ()
    with pytest.raises(ValueError, match='Ready'):
        prepare_return(workspace, (cid,), tmp_path / 'Too-soon.piriassignment')
    workspace.mark_ready(cid)
    next_return = prepare_return(workspace, (cid,), tmp_path / 'Reference-next.piriassignment')
    assert next_return.manifest['cases'][0]['return_revision'] == 2


def test_source_field_unchanged_safe_update_and_actual_publish_failure_rollback(tmp_path, monkeypatch):
    store, cases, reviewer = assigned(tmp_path, 1)
    cid = cases[0].case_id
    field = CaseFieldDefinition(uuid4().hex, 'Group', 'category', categories=('A', 'B'))
    store.update_definition(replace(store.catalogue.definition, case_fields=(field,)))
    handout = export_handout(store, ('account', reviewer.user_id),
                             tmp_path / 'Safe-fields.piriassignment', {})
    workspace = open_handout(handout.path, reviewer)
    document, _ = workspace.case_document(cid)
    workspace.save_case(cid, document, fields=[dict(field_id=field.field_id,
        value='B', recorded_by=asdict(Attribution.capture(reviewer)))])
    workspace.mark_ready(cid)
    result = prepare_return(workspace, (cid,), tmp_path / 'Safe-return.piriassignment')
    old_digest, old_case = store.digest, store.catalogue.case(cid)
    original = store._publish
    monkeypatch.setattr(store, '_publish', lambda *_: (_ for _ in ()).throw(OSError('disk full')))
    with pytest.raises(OSError, match='disk full'):
        gather_return(store, result.path)
    assert store.digest == old_digest and store.catalogue.case(cid) == old_case
    monkeypatch.setattr(store, '_publish', original)
    gather_return(store, result.path)
    assert store.catalogue.case(cid).current.fields[0].value == 'B'
    assert store.catalogue.case(cid).current.fields[0].recorded_by.user_id == reviewer.user_id


def test_return_destination_collision_does_not_reserve_revision(tmp_path):
    store, cases, reviewer, workspace = review_setup(tmp_path)
    cid = cases[0].case_id
    doc, _ = workspace.case_document(cid)
    workspace.save_case(cid, doc); workspace.mark_ready(cid)
    destination = tmp_path / 'Occupied.piriassignment'
    destination.write_text('keep')
    with pytest.raises(ValueError, match='new'):
        prepare_return(workspace, (cid,), destination)
    assert workspace.index['returns'] == {} and destination.read_text() == 'keep'


def test_comment_only_gather_preserves_source_finalized_checkpoint(tmp_path):
    store, cases, reviewer = assigned(tmp_path, 1)
    cid = cases[0].case_id
    handout = export_handout(store, ('account', reviewer.user_id),
                             tmp_path / 'Comments-handout.piriassignment', {})
    workspace = open_handout(handout.path, reviewer)
    document, _ = workspace.case_document(cid)
    workspace.save_case(cid, document, new_comments=('Reviewer note',))
    workspace.mark_ready(cid)
    result = prepare_return(workspace, (cid,), tmp_path / 'Comments-return.piriassignment')
    store.review_case(cid, 'finalized', store.user)
    before = store.catalogue.case(cid)
    gather_return(store, result.path)
    after = store.catalogue.case(cid)
    assert after.workflow_state == 'finalized'
    assert after.current == before.current
    assert len(after.comments) == len(before.comments) + 1


def test_accepted_b_local_schema_two_upgrades_without_losing_ready(tmp_path):
    store, cases, reviewer, workspace = review_setup(tmp_path)
    cid = cases[0].case_id
    document, _ = workspace.case_document(cid)
    workspace.save_case(cid, document); workspace.mark_ready(cid)
    path = workspace.root / 'index.json'
    old = dict(workspace.index, schema_version=2)
    old.pop('returns')
    path.write_text(json.dumps(old))
    from piriview.batch.assignment_handout import _load_index, ReviewerWorkspace
    upgraded = ReviewerWorkspace(workspace.root, reviewer, _load_index(path))
    assert upgraded.case_state(cid) == 'ready' and upgraded.index['returns'] == {}
    prepared = prepare_return(upgraded, (cid,), tmp_path / 'Migrated-return.piriassignment')
    assert prepared.manifest['cases'][0]['return_revision'] == 1
    assert json.loads(path.read_text())['schema_version'] == 3
