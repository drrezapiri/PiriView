"""Run real Batch controls and compare saved outputs with independent synthetic truth."""
from dataclasses import replace
import json
import os
from pathlib import Path
import sys
import tempfile
from uuid import uuid4

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QTabWidget, QLineEdit, QScrollArea, QMessageBox
from unittest.mock import patch

import batch_case
import capture
from capture import settle, shot, window, ImportPreviewDialog, ImportRole
from piriview.batch.models import Definition, CaseFieldDefinition
from piriview.core.provenance import Attribution
from piriview.ui.batch_items import BatchItemsDialog
from piriview.ui.batch_workspace import DatasetSnapshotDialog, CaseFieldSchemaDialog
from piriview.ui.batch_datasets import DatasetVersionsDialog
from piriview.ui.batch_statistics import BatchStatisticsDialog, ComparisonMappingDialog
from piriview.ui.batch_statistics_options import CalculationOptionsDialog


def show(widget, name, *size):
    if size:
        widget.resize(*size)
    widget.show()
    settle()
    shot(widget, name)


def register(code, *, illustrate=True):
    files = sorted(Path('Blocks', code).glob('*.nii.gz'))
    scan = c.scan_import(files)
    d = BatchItemsDialog(b, scan, manager)
    s = d.session
    by_name = {item.name.split('.')[0]: item.key for item in scan.candidates}
    image = by_name['Signal' + code]
    for key in ('Ref', 'Test'):
        identity = by_name[key + code]
        s.set_role(identity, ImportRole.SEGMENTATION)
        s.set_reference(identity, image)
    s.names[image] = 'Case ' + code
    d.refresh()
    p, = s.proposals()
    if illustrate and code == 'A':
        show(d, 'sources', 1460, 490)
    viewer, prepared = s.prepare(p)
    preview = ImportPreviewDialog(viewer, prepared, d)
    if illustrate:
        preview.slider.setValue(5)
        show(preview, 'preview' if code == 'A' else 'slice' + code.lower(), 900, 690)
    preview.accept()
    s.confirm_preview(p)
    d.refresh()
    if illustrate and code == 'A':
        shot(d, 'ready')
    added, failed = s.add_ready()
    assert len(added) == 1, failed
    d.close()
    viewer.clear_workspace()
    manager.refresh()
    return added[0].case_id


def project():
    definition = Definition(uuid4().hex, 'Block study', Attribution.capture(c.current_user),
                            'Check both masks on the signal image.', (), ('image',),
                            'Inspect all occupied slices.')
    b.attach(b.create(Path('Blocks.piribatch'), definition))
    actions.show()
    manager.resize(1540, 990)
    form, _ = manager._definition_form(definition)
    show(form, 'project', 590, 420)
    form.reject()
    ids = tuple(register(k) for k in 'ABC')
    manager.select_entire_batch()
    manager.table.expandAll()
    show(manager, 'tree')
    manager.table.collapseAll()
    manager.table.topLevelItem(0).setExpanded(True)
    manager.table.setCurrentItem(manager.table.topLevelItem(0))
    shot(manager.table, 'one')
    show(manager.advanced_dialog, 'advanced')
    manager.advanced_dialog.hide()
    manager.audit_geometry()
    show(manager.advanced_dialog, 'audited')
    manager.advanced_dialog.hide()
    assert actions.start(ids[0])
    shot(actions.review_palette, 'review')
    shot(w, 'viewer')
    assert actions.end()
    field = CaseFieldDefinition(uuid4().hex, 'Score', 'scalar', 'points')
    store = b.store
    store.update_definition(replace(definition, case_fields=(field,)))
    for i, cid in enumerate(ids, 1):
        case = store.catalogue.case(cid)
        store.set_case_fields(cid, {field.field_id: i}, user=c.current_user, expected_checkpoint=case.current.file_id)
    manager.refresh()
    manager.select_entire_batch()
    manager.scalar_filter.setText('Score >= 2')
    shot(manager.table, 'filtered')
    shot(manager, 'filter')
    manager.scalar_filter.clear()
    schema = CaseFieldSchemaDialog(store.catalogue.definition.case_fields, manager)
    show(schema, 'schema')
    schema.reject()
    store.review_cases(ids, 'ready', c.current_user, 'Both maps checked', requirements_confirmed=True)
    manager.refresh()
    shot(manager.table, 'reviewed')
    cases = tuple(store.catalogue.case(cid) for cid in ids)
    d = DatasetSnapshotDialog(store.catalogue.definition, cases, manager, unified=True)
    d.dataset_id.setText('blocks')
    d.confirmed.setChecked(True)
    show(d, 'dataset', 830, 375)
    identity, title, selections = d.values()
    d.reject()
    dataset = b.create_dataset(selections, Path('Blocks.piridataset'), identity, title)
    versions = DatasetVersionsDialog(manager, dataset)
    show(versions, 'draft', 980, 375)
    dataset.publish(store)
    from PySide6.QtWidgets import QDialog, QPlainTextEdit
    from piriview.ui.batch_datasets import inspect_package

    def inspect_version(dialog):
        show(dialog, 'contents', 735, 615)
        details = dialog.findChild(QPlainTextEdit)
        details.verticalScrollBar().setValue(details.verticalScrollBar().maximum())
        shot(details, 'evidence')
        dialog.accept()
        return QDialog.DialogCode.Accepted

    package = dataset.open_version()
    assert len(package.cases) == 3
    with patch.object(QDialog, 'exec', inspect_version):
        inspect_package(package, versions)
    dataset.new_draft(store, 1)
    dataset.remove_cases(store, [ids[2]])
    versions.refresh()
    shot(versions, 'clone')
    dataset.publish(store)
    assert len(dataset.open_version(2).cases) == 2 and len(dataset.open_version(1).cases) == 3
    versions.refresh()
    shot(versions, 'published')
    versions.reject()
    return ids


def figures(ids):
    from piriview.ui.batch_assignments import AssignmentManagementWindow, PendingRecipientDialog
    from piriview.ui.project_export import ProjectExportDialog
    from piriview.ui.batch_inference import BatchInferenceDialog
    from PySide6.QtWidgets import QDialog
    for name, dialog in (
        ('assign', AssignmentManagementWindow(b.store, manager, initial_case_ids=ids)),
        ('pending', PendingRecipientDialog(manager)),
        ('inference', BatchInferenceDialog(actions, ids, manager)),
        ('native', ProjectExportDialog(manager, selected_count=2, total_count=3))):
        show(dialog, name)
        dialog.reject()

    def inspect(name):
        def grab(d):
            show(d, name)
            d.reject()
            return QDialog.DialogCode.Rejected
        return grab

    for name, operation in [('history', manager.show_review_history),
                            ('approve', lambda: manager.review('finalized')),
                            ('values', lambda: manager.edit_fields(case_ids=(ids[0],))),
                            ('blank', lambda: manager.label_action('add')),
                            ('comment', manager.add_comment)]:
        with patch.object(QDialog, 'exec', inspect(name)):
            operation()
    for name, menu in [('addmenu', manager.add_cases_menu), ('items', manager.item_actions_menu),
                       ('labels', manager.label_actions_menu)]:
        show(menu, name)
        menu.hide()
    b.export_case_files(ids[:2], Path('Native'), binary_masks=True)
    assert len(list(Path('Native').glob('case_*/case_manifest.json'))) == 2


def statistics(ids):
    import zipfile
    from threading import Event
    from piriview.batch import statistics as jobs
    from piriview.batch.statistics_presets import save_preset, load_preset
    from piriview.app.batch_statistics import execute_job
    key = json.loads(Path('Blocks/Checks.json').read_text())
    d = BatchStatisticsDialog(actions, ids, manager)
    show(d, 'quant', 1020, 1200)
    d._clear_labels()
    for i, choice in enumerate(d.choices):
        node = d.saved_tree.topLevelItem(i)
        for j in range(node.childCount()):
            seg = node.child(j)
            if seg.text(0).startswith('Ref'):
                seg.setExpanded(True)
                seg.child(0).setCheckState(0, Qt.CheckState.Checked)
    settle()
    assert d.run_button.isEnabled()
    shot(d.saved_tree, 'selection')
    shot(d, 'volume')
    scroll = d.tabs.widget(0)
    bar = scroll.verticalScrollBar()
    bar.setValue(bar.maximum())
    shot(scroll, 'calcbuttons')
    opt = CalculationOptionsDialog(d.plan(for_settings=True), d)
    opt.automatic.setChecked(False)
    show(opt, 'metrics', 855, 795)
    sc = opt.metrics.findChild(QScrollArea).verticalScrollBar()
    sc.setValue(312)
    shot(opt, 'distribution')
    sc.setValue(560)
    shot(opt, 'geometry')
    sc.setValue(sc.maximum())
    shot(opt, 'special')
    opt.findChild(QTabWidget).setCurrentIndex(1)
    shot(opt, 'bins')
    opt.clinical.ct.setChecked(True)
    opt.clinical.pet.setChecked(True)
    shot(opt, 'clinical')
    opt.clinical.rule.setCurrentIndex(2)
    opt.clinical.threshold.setValue(40)
    shot(opt, 'uptake')
    opt.clinical.pet.setChecked(False)
    opt.clinical.ct.setChecked(False)
    opt.clinical.primary.enabled.setChecked(True)
    opt.clinical.primary.low.setValue(100)
    opt.clinical.primary.high.setValue(120)
    shot(opt, 'ranges')
    range_options = opt.clinical.options().record()
    opt.reject()
    plan = d.plan()
    save_preset('options.json', plan)
    assert not load_preset('options.json', 'calculation').case_selections

    def execute(plan, name, interrupt=False):
        jid = b.create_statistics_job(ids, plan)
        stop = Event()

        def report(fraction, message):
            if interrupt and 'Case B' in message:
                stop.set()
        result = execute_job(b.store, jid, stop, report)
        if interrupt:
            assert result['cases'][0]['status'] == 'succeeded'
            first = result['cases'][0]['result_digest']
            d.refresh_jobs(jid)
            d.table.resizeColumnsToContents()
            shot(d.history_tabs, 'cancelled')
            result = execute_job(b.store, jid)
            assert result['cases'][0]['result_digest'] == first
        print(name, [(r['status'], r['reason']) for r in result['cases']])
        assert all(r['status'] == 'succeeded' for r in result['cases'])
        d.refresh_jobs(jid)
        d.table.resizeColumnsToContents()
        shot(d.history_tabs, name + 'done')
        from piriview.quantification.export_profile import StatisticsExportProfile
        for suffix, fmt in (('.zip', 'csv_zip'), ('.xlsx', 'xlsx')):
            profile = None if name.startswith('match') else StatisticsExportProfile(format=fmt)
            b.export_statistics_job(jid, name + suffix, fmt, profile=profile)
        with zipfile.ZipFile(name + '.zip') as z:
            print(name, z.namelist())
            assert z.testzip() is None
            for file in z.namelist():
                if file.endswith('.csv'):
                    (capture.output.parent / (name + '-' + Path(file).name)).write_bytes(z.read(file))
        if Path(name + '.xlsx').is_file():
            with zipfile.ZipFile(name + '.xlsx') as z:
                assert z.testzip() is None
        return jid, result

    jid, result = execute(plan, 'quant', True)
    shot(d, 'finished')
    import csv
    rows = list(csv.DictReader((capture.output.parent / 'quant-results_long.csv').open()))
    for letter in 'ABC':
        values = {row['Measurement'].lstrip("'"): float(row['Value']) for row in rows
                  if row['Case'].endswith(letter) and row['Value']}
        expected = key[letter]['reference']
        for field, column in [('count', 'Region positions'), ('population_sd', 'Population SD'),
                              ('mean', 'Mean'), ('minimum', 'Minimum'), ('maximum', 'Maximum')]:
            np.testing.assert_allclose(values[column], expected[field])
        np.testing.assert_allclose(values['Volume'], 1000 * expected['ml'])
    d.tabs.setCurrentIndex(1)
    shot(d.export_options, 'export')
    profile = d.export_options
    profile.format.setCurrentIndex(1)
    profile.destination.setCurrentIndex(1)
    profile.names.setChecked(False)
    profile.all_metrics.setChecked(False)
    for i in range(profile.metrics.count()):
        profile.metrics.item(i).setCheckState(Qt.CheckState.Checked if profile.metrics.item(i).data(Qt.ItemDataRole.UserRole) in ('mean', 'volume_mm3', 'region_count') else Qt.CheckState.Unchecked)
    shot(profile, 'percase')
    save_preset('layout.json', profile.value())
    layout = load_preset('layout.json', 'export')
    b.export_statistics_job(jid, 'Separated', 'csv_zip', profile=layout)
    print('per-case', [x.name for x in Path('Separated').iterdir()])
    d.tabs.setCurrentIndex(0)
    execute(replace(plan, clinical_options=range_options), 'filterrun')
    with (capture.output.parent / 'filterrun-results_long.csv').open() as source:
        filtered = {r['Measurement'].lstrip(chr(39)): float(r['Value']) for r in csv.DictReader(source)
                    if r['Case'].endswith('A') and r['Value']}
    np.testing.assert_allclose(filtered['Filtered mean'], 17873 / 162)
    assert filtered['Filtered samples'] == 162 and filtered['Filtered volume'] == 324
    d.scope.setCurrentIndex(1)
    d.first.setValue(6)
    settle()
    bar.setValue(bar.maximum())
    shot(scroll, 'single')
    execute(d.plan(), 'slice')
    d.scope.setCurrentIndex(2)
    d.first.setValue(5)
    d.last.setValue(8)
    settle()
    bar.setValue(bar.maximum())
    shot(scroll, 'stack')
    execute(d.plan(), 'range')
    with (capture.output.parent / 'range-per_slice.csv').open() as source:
        means = [float(row['Value']) for row in csv.DictReader(source)
                 if row['Measurement'].endswith('Mean') and row['Case'].endswith('A')]
        np.testing.assert_allclose(means, [101.5, 111.5, 121.5, 131.5])
    d.analysis_type.setCurrentIndex(1)
    d.micro_summary.setChecked(True)
    d.surface_tolerance.setValue(1)
    d.comparison_table.resizeColumnsToContents()
    settle()
    bar.setValue(0)
    shot(scroll, 'blankpair')
    for i, choice in enumerate(d.choices):
        cid = choice.case_id
        a, t, _ = d.comparison_controls[cid]
        left, right = sorted(choice.segmentations, key=lambda x: x.name)
        a.setCurrentIndex(a.findData(left.segmentation_id))
        t.setCurrentIndex(t.findData(right.segmentation_id))
        m = ComparisonMappingDialog(left, right, parent=d)
        show(m, 'suggest' + str(i), 1100, 303)
        if i == 2:
            m._add_pair(1, 7)
        for row in range(m.table.rowCount()):
            ref = m.table.cellWidget(row, 0).currentData()
            m.table.cellWidget(row, 4).setText('Block' if ref == 1 else 'Marker')
        shot(m, 'map' + str(i))
        d.comparison_pairs[cid] = m.pairs()
        d.cohort_mappings[cid] = m.cohort_mapping(cid)
        if i == 0:
            m.table.cellWidget(0, 3).setValue(2.)
            shot(m, 'override')
        m.reject()
    d._comparison_valid()
    assert d.comparison_run.isEnabled()
    d.comparison_table.resizeColumnsToContents()
    shot(scroll, 'pairs')
    bar.setValue(bar.maximum())
    shot(scroll, 'comparisonoptions')
    for tolerance in (0, 2, 1):
        d.surface_tolerance.setValue(tolerance)
        jid, result = execute(d.comparison_plan(), 'match' + str(tolerance))
        for letter, row in zip('ABC', result['cases'], strict=True):
            pair = next(x for x in jobs.read_result(jobs.job_path(b.store, jid), row).pairs
                        if x.pair.reference_value == 1)
            truth = key[letter]
            for metric in pair.metrics:
                label = metric.metric_id.removesuffix('_count')
                expected = truth['surface_dice'][str(tolerance)] if label == 'surface_dice' else truth[label]
                np.testing.assert_allclose(metric.value, expected, atol=1e-10)
    shot(d, 'matchhistory')
    d.history_tabs.setCurrentIndex(1)
    d.resize(1590, 1200)
    shot(d.history_tabs, 'individual')
    d.history_tabs.setCurrentIndex(2)
    d.resize(1560, 1660)
    shot(d.history_tabs, 'macro')
    d.cohort_results.verticalScrollBar().setValue(d.cohort_results.verticalScrollBar().maximum())
    # The intervening columns are empty for pooled values. Narrow them as in a desktop review.
    for column in range(3, 10):
        d.cohort_results.setColumnWidth(column, 40)
    shot(d.history_tabs, 'micro')
    rows = list(csv.DictReader((capture.output.parent / 'match1-cohort summary.csv').open()))
    dice = [row for row in rows if row['group'].endswith('Block') and row['metric_id'].endswith('dice')
            and 'surface' not in row['metric_id']]
    assert len(dice) == 2
    for row in dice:
        if row['mean']:
            np.testing.assert_allclose(float(row['mean']), key['cohort']['macro_dice'])
            np.testing.assert_allclose(float(row['sd']), key['cohort']['sample_sd'])
        else:
            np.testing.assert_allclose(float(row['pooled_value']), key['cohort']['micro_dice'])
    d.cohort_results.resizeColumnsToContents()
    settle()
    d.cohort_results.horizontalScrollBar().setValue(d.cohort_results.horizontalScrollBar().maximum())
    shot(d.history_tabs, 'exclusions')
    missing = Path('Blocks/B/SignalB.nii.gz')
    hidden = missing.with_suffix('.away')
    trial = b.create_statistics_job(ids, plan)
    missing.rename(hidden)
    try:
        failed = b.run_statistics_job(trial)
        assert [x['status'] for x in failed['cases']] == ['succeeded', 'failed', 'succeeded']
        d.refresh_jobs(trial)
        d.table.resizeColumnsToContents()
        d.history_tabs.setCurrentIndex(0)
        shot(d.table, 'failed')
    finally:
        hidden.rename(missing)
    assert all(x['status'] == 'succeeded' for x in b.run_statistics_job(trial)['cases'])
    field = b.store.catalogue.definition.case_fields[0]
    b.store.set_case_fields(ids[1], {field.field_id: 4}, user=c.current_user,
                            expected_checkpoint=b.store.catalogue.case(ids[1]).current.file_id)
    assert b.run_statistics_job(trial)['cases'][1]['status'] == 'changed'
    d.refresh_jobs(trial)
    d.table.resizeColumnsToContents()
    shot(d.table, 'changed')
    d.reject()

    from piriview.batch.portable_project import export_project, import_project
    export_project(b.store, 'Travel.piribatchproject', c.current_user)
    copied = import_project('Travel.piribatchproject', 'Reopened.piribatch', c.current_user)
    assert len(copied.catalogue.cases) == 3
    print('Retained comparison summaries, original and portable copy',
          len(list(b.store.data_root.rglob('cohort-*.json'))),
          len(list(copied.data_root.rglob('cohort-*.json'))))



def two_channels():
    from piriview.app.importing import ImportChoice
    from PySide6.QtWidgets import QDialog
    b.detach()
    definition = Definition(uuid4().hex, 'Channels', Attribution.capture(c.current_user),
                            required_channels=('first', 'second'))
    b.attach(b.create(Path('Channels.piribatch'), definition))
    scan = c.scan_import(sorted(Path('Blocks/Channels').glob('*.nii.gz')))
    lookup = {item.name.split('.')[0]: item.key for item in scan.candidates}
    choices = (ImportChoice(lookup['First'], ImportRole.IMAGE, reviewed=True, confirm_ct=True),
               ImportChoice(lookup['Second'], ImportRole.IMAGE, reviewed=True),
               ImportChoice(lookup['Target'], ImportRole.SEGMENTATION, lookup['First'], True))
    c.commit_import(c.prepare_import(scan, choices, replace_workspace=True))
    from piriview.fusion.workspace import FusionWorkspace
    fusion = FusionWorkspace(c.imaging)
    fusion.select_sources(lookup['First'], lookup['Second'])
    fusion.commit(description='Dual source', confirmed=True)
    manager.refresh()

    def register_form(form):
        form.findChildren(QLineEdit)[0].setText('Channels')
        show(form, 'channels')
        form.accept()
        return QDialog.DialogCode.Accepted

    from piriview.ui.batch_workspace import Form
    with patch.object(Form, 'exec', register_form):
        manager.add()
    single, = b.store.catalogue.cases
    dialog = BatchStatisticsDialog(actions, (single.case_id,), manager)
    show(dialog, 'two', 1000, 1000)
    plan = dialog.plan()
    assert plan.channels == ('first', 'second')
    jid = b.create_statistics_job((single.case_id,), plan)
    record = b.run_statistics_job(jid)
    assert record['cases'][0]['status'] == 'succeeded', record['cases']
    b.export_statistics_job(jid, 'two.zip', 'csv_zip')
    import zipfile
    with zipfile.ZipFile('two.zip') as archive:
        data = archive.read('results_long.csv')
        assert b'516.5' in data and b'1033.0' in data
    dialog.reject()



def practice_handout():
    """Exercise local package I/O in a separate disposable project with invented identities."""
    global w, c, b, actions, manager
    from piriview.batch.models import Member
    from piriview.core.provenance import UserIdentity
    from piriview.ui.assignment_workspace import (HandoutOptionsDialog, AssignmentWorkspaceDialog,
                                                 ReturnSelectionDialog)
    from piriview.ui.batch_assignments import AssignmentManagementWindow, ReturnedAssignmentDialog
    from piriview.batch.assignment_handout import export_handout, open_handout
    from piriview.batch.assignment_return import prepare_return
    from piriview.batch.assignment_gather import review_return, gather_return

    w = capture.MainWindow(user=UserIdentity(str(uuid4()), 'Study lead'))
    c = w.controller
    c.set_user_preferences(replace(c.user_preferences(), theme='dark'))
    b = c.batch
    actions = w.batch_actions
    actions.show()
    manager = actions.dialog
    definition = Definition(uuid4().hex, 'Practice review', Attribution.capture(c.current_user),
                            'Check the Block outline against the original.', (), ('image',))
    b.attach(b.create(Path('Practice.piribatch'), definition))
    ids = tuple(register(k, illustrate=False) for k in 'AB')
    store = b.store
    reader = UserIdentity(str(uuid4()), 'Reader')
    store.update_members((Member(reader, ('reviewer',)),))
    recipient = ('account', reader.user_id)
    store.allocate_cases(ids, (recipient,))
    from piriview.ui.batch_transfer import PortableProjectUsersDialog
    transfer = PortableProjectUsersDialog(store.catalogue, c.current_user, (reader,), manager)
    show(transfer, 'matches', 640, 315)
    assert transfer.user_mapping()[reader.user_id] == reader.user_id
    transfer.reject()
    team = AssignmentManagementWindow(store, manager, initial_case_ids=ids)
    show(team, 'allocated')
    opts = HandoutOptionsDialog(store, ids, team)
    for name, combo in opts.choices.items():
        combo.setCurrentIndex(1 if name.startswith('Test') else 2)
    show(opts, 'handout')
    export_handout(store, recipient, Path('Review.piriassignment'), opts.roles(), missing_choice='proceed')
    opts.reject()
    work = open_handout('Review.piriassignment', reader)
    doc, _ = work.case_document(ids[0])
    work.save_case(ids[0], doc)
    work.mark_ready(ids[0])
    view = AssignmentWorkspaceDialog(w, work)
    show(view, 'reviewer')
    ready = ReturnSelectionDialog(work, view)
    show(ready, 'returning')
    assert ready.selected() == ids[:1]
    prepare_return(work, ready.selected(), 'Return.piriassignment')
    ready.reject()
    review = review_return(store, 'Return.piriassignment')
    choices = ReturnedAssignmentDialog(review, team)
    show(choices, 'gather')
    masks, fields = choices.decisions()
    gather_return(store, 'Return.piriassignment', mask_choices=masks, field_choices=fields,
                  case_ids=choices.selected_cases(), expected_digest=store.digest,
                  expected_return_sha256=review.sha256)
    choices.reject()
    work.close()
    print('Local handout and return complete')



def error(*args, **kwargs):
    raise AssertionError(str(args[1:3]))


def replay():
    global w, c, b, actions, manager
    w = window()
    c = w.controller
    b = c.batch
    actions = w.batch_actions
    actions.show()
    manager = actions.dialog
    ids = project()
    figures(ids)
    statistics(ids)
    two_channels()
    practice_handout()
    return ids


if __name__ == '__main__':
    capture.output = Path(sys.argv[1]).resolve()
    capture.output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp, patch.object(QMessageBox, 'warning', error):
        os.chdir(tmp)
        os.environ.update(HOME=tmp, XDG_CONFIG_HOME=tmp, XDG_DATA_HOME=tmp)
        for key, data in batch_case.cohort().items():
            path = Path(key)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        app = QApplication.instance() or QApplication([])
        replay()
