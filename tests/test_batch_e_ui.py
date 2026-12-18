"""BATCH-E tree field presentation and active Review Save integration."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox, QDialog, QPlainTextEdit, QColorDialog, QComboBox
from PySide6.QtGui import QColor
from uuid import uuid4
import pytest

from piriview.batch.models import CaseFieldDefinition
from piriview.ui.batch_workspace import NODE_ROLE, Form, CaseFieldSchemaDialog
from test_batch import setup_batch, register
from test_batch_e_fields import setup_fields
from test_import_ui import app, viewer


def test_case_field_tree_search_scalar_filter_and_optional_dataset_group(viewer, app, tmp_path):
    controller = setup_batch(tmp_path)
    viewer.controller.batch.attach(controller.batch.store)
    case = register(viewer.controller, tmp_path, 0, presentation=viewer.project_presentation())
    store = viewer.controller.batch.store
    category, scalar = setup_fields(store)
    store.set_case_fields(case.case_id, {category.field_id: 'Unknown', scalar.field_id: 0},
        user=viewer.controller.current_user, expected_checkpoint=case.current.file_id)
    actions = viewer.batch_actions
    actions.show(); app.processEvents()
    dialog = actions.dialog
    root = dialog.table.topLevelItem(0)
    group = next(root.child(index) for index in range(root.childCount())
                 if root.child(index).data(0, NODE_ROLE) == 'case_fields')
    assert group.flags() & Qt.ItemFlag.ItemIsUserCheckable
    assert group.childCount() == 2
    assert all(not group.child(i).flags() & Qt.ItemFlag.ItemIsUserCheckable for i in range(group.childCount()))
    assert any('Unknown' in group.child(i).text(0) for i in range(2))
    root.setCheckState(0, Qt.CheckState.Checked)
    assert dialog.selected_ids() == (case.case_id,)
    assert dialog.selected_case_fields()[case.case_id] == (category.field_id, scalar.field_id)
    group.setCheckState(0, Qt.CheckState.Unchecked)
    assert dialog.selected_ids() == (case.case_id,)
    assert case.case_id not in dialog.selected_case_fields()
    dialog.search.setText('unknown')
    assert not root.isHidden()
    dialog.search.setText('unrelated')
    assert root.isHidden()
    dialog.search.clear()
    dialog.scalar_filter.setText('Score >= 0')
    assert not root.isHidden()
    dialog.scalar_filter.setText('Score > 0')
    assert root.isHidden()


def test_active_field_draft_is_saved_with_normal_review_checkpoint(viewer, app, tmp_path, monkeypatch):
    controller = setup_batch(tmp_path)
    viewer.controller.batch.attach(controller.batch.store)
    case = register(viewer.controller, tmp_path, 0, presentation=viewer.project_presentation())
    field = setup_fields(viewer.controller.batch.store)[0]
    actions = viewer.batch_actions
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Discard)
    assert actions.start(case.case_id)
    viewer.controller.batch.pending_case_fields[field.field_id] = 'Positive'
    actions.refresh(); app.processEvents()
    assert actions.save_state.text().startswith('Unsaved changes')
    assert actions.save()
    saved = viewer.controller.batch.store.catalogue.case(case.case_id)
    assert saved.current.fields[0].value == 'Positive'
    assert len(saved.checkpoints) == 2
    assert not viewer.controller.batch.pending_case_fields


def test_review_palette_edits_only_active_case_field_and_saves_with_checkpoint(viewer, app, tmp_path, monkeypatch):
    owner = setup_batch(tmp_path)
    viewer.controller.batch.attach(owner.batch.store)
    first, other = [register(viewer.controller, tmp_path, i,
                              presentation=viewer.project_presentation()) for i in (0, 1)]
    field = setup_fields(viewer.controller.batch.store)[0]
    actions = viewer.batch_actions
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Discard)
    actions.show(); app.processEvents()
    assert actions.start(first.case_id)
    actions.dialog.table.topLevelItem(1).setCheckState(0, Qt.CheckState.Checked)
    assert actions.dialog.selected_ids() == (other.case_id,)
    assert actions.case_values_button.isEnabled()
    def enter(form):
        category = next(combo for combo in form.findChildren(QComboBox)
                        if combo.accessibleName() == 'Category field value')
        category.setCurrentIndex(category.findData('Positive'))
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(Form, 'exec', enter)
    actions.case_values_button.click()
    assert viewer.controller.batch.pending_case_fields == {field.field_id: 'Positive'}
    assert actions.save_state.text().startswith('Unsaved changes')
    assert actions.save()
    saved = viewer.controller.batch.store.catalogue.case(first.case_id)
    assert saved.current.fields[0].value == 'Positive' and len(saved.checkpoints) == 2
    assert viewer.controller.batch.store.catalogue.case(other.case_id).current.fields == ()


def test_finalize_review_note_appears_in_history_dialog_not_comments(viewer, app, tmp_path, monkeypatch):
    owner = setup_batch(tmp_path)
    viewer.controller.batch.attach(owner.batch.store)
    case = register(viewer.controller, tmp_path, 0, presentation=viewer.project_presentation())
    actions = viewer.batch_actions
    actions.show(); app.processEvents()
    def enter(form):
        form.findChild(QPlainTextEdit).setPlainText('Approved after review')
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(Form, 'exec', enter)
    assert actions.dialog.review('finalized', (case.case_id,))
    saved = viewer.controller.batch.store.catalogue.case(case.case_id)
    assert saved.workflow_state == 'finalized'
    assert saved.reviews[-1].note == 'Approved after review' and saved.comments == ()
    root = actions.dialog.table.topLevelItem(0)
    assert actions.dialog.history_button.isEnabled()
    assert not any(root.child(i).data(0, NODE_ROLE) == 'review_history'
                   for i in range(root.childCount()))
    assert not any(root.child(i).data(0, NODE_ROLE) == 'comments' for i in range(root.childCount()))
    history = []
    def inspect(dialog):
        details = dialog.findChild(QPlainTextEdit)
        history.append((dialog.windowTitle(), details.toPlainText(), details.isReadOnly()))
        return QDialog.DialogCode.Accepted
    with monkeypatch.context() as history_patch:
        history_patch.setattr(QDialog, 'exec', inspect)
        actions.dialog.show_review_history()
    assert len(history) == 1 and history[0][2]
    assert 'Review history' in history[0][0]
    assert 'Finalized' in history[0][1] and 'Approved after review' in history[0][1]
    assert saved.current.file_id in history[0][1]
    def comment(form):
        form.findChild(QPlainTextEdit).setPlainText('Separate shared comment')
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(Form, 'exec', comment)
    actions.dialog.add_comment()
    current = viewer.controller.batch.store.catalogue.case(case.case_id)
    assert len(current.checkpoints) == len(saved.checkpoints)
    assert current.reviews == saved.reviews and current.comments[0].body == 'Separate shared comment'
    root = actions.dialog.table.topLevelItem(0)
    assert any(root.child(i).data(0, NODE_ROLE) == 'comments' for i in range(root.childCount()))
    assert not any(root.child(i).data(0, NODE_ROLE) == 'review_history'
                   for i in range(root.childCount()))


def test_define_field_for_highlighted_case_then_enter_value_and_show_comment(viewer, app, tmp_path, monkeypatch):
    owner = setup_batch(tmp_path, labels=())
    viewer.controller.batch.attach(owner.batch.store)
    first, other = [register(viewer.controller, tmp_path, i,
                              presentation=viewer.project_presentation()) for i in (0, 1)]
    actions = viewer.batch_actions
    actions.show(); app.processEvents()
    dialog = actions.dialog
    dialog.table.setCurrentItem(dialog.table.topLevelItem(0))
    assert not dialog.selected_ids()
    field = CaseFieldDefinition(uuid4().hex, 'Stage', 'category', categories=('I', 'II'))
    def define(d):
        d.fields.append(field)
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(CaseFieldSchemaDialog, 'exec', define)
    dialog.edit_schema()
    assert dialog.batch.store.catalogue.case(first.case_id).case_field_ids == (field.field_id,)
    assert dialog.batch.store.catalogue.case(other.case_id).case_field_ids == ()
    root = dialog.table.topLevelItem(0)
    group = next(root.child(i) for i in range(root.childCount())
                 if root.child(i).data(0, NODE_ROLE) == 'case_fields')
    assert group.childCount() == 1 and root.isExpanded() and group.isExpanded()
    assert dialog.fields_button.isEnabled() and dialog.comment_button.isEnabled()
    other_root = dialog.table.topLevelItem(1)
    assert all(other_root.child(i).data(0, NODE_ROLE) != 'case_fields'
               for i in range(other_root.childCount()))
    def enter(d):
        from PySide6.QtWidgets import QComboBox
        category = next(combo for combo in d.findChildren(QComboBox)
                        if combo.accessibleName() == 'Category field value')
        category.setCurrentIndex(category.findData('II'))
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(Form, 'exec', enter)
    dialog.table.setCurrentItem(group.child(0))
    dialog._activate_item(group.child(0))
    assert dialog.batch.store.catalogue.case(first.case_id).current.fields[0].value == 'II'
    assert dialog.batch.store.catalogue.case(other.case_id).current.fields == ()

    def comment(d):
        d.findChild(QPlainTextEdit).setPlainText('Follow-up review')
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(Form, 'exec', comment)
    dialog.add_comment()
    case = dialog.batch.store.catalogue.case(first.case_id)
    assert len(case.comments) == 1 and case.comments[0].body == 'Follow-up review'
    root = dialog.table.topLevelItem(0)
    comments = next(root.child(i) for i in range(root.childCount())
                    if root.child(i).data(0, NODE_ROLE) == 'comments')
    assert root.isExpanded() and comments.isExpanded()
    assert comments.child(0).text(0) == 'Follow-up review'


def test_add_blank_label_from_highlighted_image_only_case(viewer, app, tmp_path, monkeypatch):
    owner = setup_batch(tmp_path, labels=())
    viewer.controller.batch.attach(owner.batch.store)
    case = register(viewer.controller, tmp_path, 0, presentation=viewer.project_presentation())
    actions = viewer.batch_actions
    actions.show(); app.processEvents()
    dialog = actions.dialog
    dialog.table.setCurrentItem(dialog.table.topLevelItem(0))
    assert dialog.label_actions_button.isEnabled()
    def enter(d):
        from PySide6.QtWidgets import QLineEdit
        d.findChild(QLineEdit).setText('New label')
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(Form, 'exec', enter)
    monkeypatch.setattr(QColorDialog, 'getColor', lambda *args: QColor(4, 5, 6))
    dialog.label_action('add')
    saved = dialog.batch.store.catalogue.case(case.case_id)
    assert len(saved.segmentation_ids) == 1 and len(saved.checkpoints) == 2
    assert dialog.batch.store.case_outline(case.case_id).segmentations[0].labels[0].name == 'New label'


@pytest.mark.parametrize('destination', ('existing', 'new', 'unselected'))
def test_add_label_requires_choice_of_existing_or_new_segmentation(
        viewer, app, tmp_path, monkeypatch, destination):
    owner = setup_batch(tmp_path)
    viewer.controller.batch.attach(owner.batch.store)
    case = register(viewer.controller, tmp_path, 0, presentation=viewer.project_presentation())
    original = viewer.controller.batch.store.catalogue.case(case.case_id)
    actions = viewer.batch_actions
    actions.show(); app.processEvents()
    dialog = actions.dialog
    dialog.table.setCurrentItem(dialog.table.topLevelItem(0))
    warnings = []
    monkeypatch.setattr(actions, 'warn', lambda message: warnings.append(str(message)))
    def enter(form):
        from PySide6.QtWidgets import QLineEdit, QComboBox
        form.findChild(QLineEdit).setText('Fresh label')
        selection = next(combo for combo in form.findChildren(QComboBox)
                         if combo.accessibleName().startswith('Label destination'))
        assert selection.count() == 3
        assert selection.itemText(1).startswith('Existing: ')
        assert selection.itemText(2) == 'Create a new segmentation'
        if destination != 'unselected':
            index = next(i for i in range(1, selection.count())
                         if selection.itemData(i)[0] == destination)
            selection.setCurrentIndex(index)
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(Form, 'exec', enter)
    monkeypatch.setattr(QColorDialog, 'getColor', lambda *args: QColor(4, 5, 6))
    dialog.label_action('add')
    saved = viewer.controller.batch.store.catalogue.case(case.case_id)
    if destination == 'unselected':
        assert saved == original and warnings and 'Choose where' in warnings[0]
        return
    assert not warnings and len(saved.checkpoints) == len(original.checkpoints) + 1
    outlines = viewer.controller.batch.store.case_outline(case.case_id).segmentations
    if destination == 'existing':
        assert saved.segmentation_ids == original.segmentation_ids
        assert len(outlines) == 1 and any(label.name == 'Fresh label' for label in outlines[0].labels)
    else:
        assert len(saved.segmentation_ids) == len(original.segmentation_ids) + 1
        assert any(len(mask.labels) == 1 and mask.labels[0].name == 'Fresh label' for mask in outlines)


def test_add_label_can_target_one_of_multiple_existing_segmentations(viewer, app, tmp_path, monkeypatch):
    owner = setup_batch(tmp_path)
    viewer.controller.batch.attach(owner.batch.store)
    case = register(viewer.controller, tmp_path, 0, presentation=viewer.project_presentation())
    store = viewer.controller.batch.store
    with_second = store.edit_label(case.case_id, None, 'add', name='Second original',
        user=viewer.controller.current_user, expected_checkpoint=case.current.file_id)
    second_id = next(s for s in with_second.segmentation_ids if s != case.segmentation_ids[0])
    actions = viewer.batch_actions
    actions.show(); app.processEvents()
    dialog = actions.dialog
    dialog.table.setCurrentItem(dialog.table.topLevelItem(0))
    def choose(form):
        from PySide6.QtWidgets import QLineEdit, QComboBox
        form.findChild(QLineEdit).setText('Only in second')
        destination = next(combo for combo in form.findChildren(QComboBox)
                           if combo.accessibleName().startswith('Label destination'))
        assert destination.count() == 4
        destination.setCurrentIndex(next(i for i in range(1, destination.count())
            if destination.itemData(i)[0] == 'existing' and destination.itemData(i)[1] == second_id))
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(Form, 'exec', choose)
    monkeypatch.setattr(QColorDialog, 'getColor', lambda *args: QColor(4, 5, 6))
    dialog.label_action('add')
    saved = store.catalogue.case(case.case_id)
    assert saved.segmentation_ids == with_second.segmentation_ids
    assert len(saved.checkpoints) == len(with_second.checkpoints) + 1
    outlines = {seg.segmentation_id: seg for seg in store.case_outline(case.case_id).segmentations}
    assert all(label.name != 'Only in second' for label in outlines[case.segmentation_ids[0]].labels)
    assert any(label.name == 'Only in second' for label in outlines[second_id].labels)
