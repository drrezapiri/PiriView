"""TRAIN-02A.2: exported handoff, independent preparation and saved domain state."""
from dataclasses import replace
import json
import shutil
from pathlib import Path

import pytest
from PySide6.QtWidgets import QMessageBox, QPushButton
from test_batch_experiment import dataset
from test_import_ui import app, viewer  # noqa: F401 -- fixtures

from piriview.ai.experiments import ExperimentState, import_portable_dataset, verify_portable_dataset
from piriview.ai.experiments.document import ExperimentDocument, companion_path
from piriview.ai.experiments.preparation import propose_partitions, validate_preparation
from piriview.ai.training.nnunet import NNUNetBackendAdapter
from piriview.ai.training.pipeline import read_single_model_pipeline
from piriview.batch.dataset import DatasetCaseSelection
from piriview.batch.package import export_dataset_package
from piriview.ui import ai_experiment as ui
from piriview.ui import ai_experiment_preparation as editor_ui


def exported(tmp_path, **kwargs):
    c, source, snapshot, options = dataset(tmp_path, **kwargs)
    package = export_dataset_package(source, c.batch.store, tmp_path / 'Study.piridataset', c.current_user)
    options = replace(options, recipe=replace(options.recipe, normalization='training_zscore'))
    return c, package, import_portable_dataset(package.root), options


def inventory(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob('*') if p.is_file()}


def test_export_publishes_bound_unconfigured_companion_without_dataset_changes(tmp_path):
    c, package, imported, _ = exported(tmp_path)
    path = companion_path(package.root)
    assert path.name == 'Study.piriexperiment.json' and path.parent == package.root.parent
    assert not path.is_relative_to(package.root)
    value = json.loads(path.read_bytes())
    assert value['configuration'] == {'preparation': None}
    assert value['dataset']['manifest_sha256'] == imported.manifest_sha256
    document, configuration = ExperimentDocument.load(imported)
    assert document.experiment_id == value['experiment_id']
    assert configuration.dataset is imported and configuration.preparation is None and configuration.pipeline is None
    before = inventory(imported.path)
    assert verify_portable_dataset(imported) == imported
    assert inventory(imported.path) == before and not c.batch.active


def test_version_publication_has_one_companion_per_exact_revision(tmp_path):
    c, source, snapshot, options = dataset(tmp_path)
    selections = tuple(DatasetCaseSelection(case.case_id, snapshot.cases[i].targets['labels'].completeness)
                       for i, case in enumerate(c.batch.store.catalogue.cases))
    versions = c.batch.create_dataset(selections, tmp_path / 'Versions.piridataset', 'versions', 'Versions')
    first = versions.publish(c.batch.store)
    first_raw = companion_path(first.root).read_bytes()
    versions.new_draft(c.batch.store, 1)
    second = versions.publish(c.batch.store)
    latest = import_portable_dataset(versions.root)
    doc, config = ExperimentDocument.load(latest)
    assert doc.path == companion_path(second.root)
    assert config.dataset.snapshot.revision == 2
    assert companion_path(first.root).read_bytes() == first_raw
    assert json.loads(first_raw)['experiment_id'] != doc.experiment_id


def test_existing_companion_cannot_be_overwritten_by_export(tmp_path):
    c, source, snapshot, _ = dataset(tmp_path)
    target = tmp_path / 'Study.piridataset'
    companion_path(target).write_text('existing experiment')
    with pytest.raises(FileExistsError, match='companion'):
        export_dataset_package(source, c.batch.store, target, c.current_user)
    assert not target.exists() and companion_path(target).read_text() == 'existing experiment'


def test_failed_package_rename_removes_only_new_companion(tmp_path, monkeypatch):
    from piriview.batch import package as package_module
    c, source, snapshot, _ = dataset(tmp_path)
    target = tmp_path / 'Study.piridataset'
    original = package_module.os.rename
    def fail(source, destination):
        if Path(destination) == target:
            raise OSError('simulated publication failure')
        return original(source, destination)
    monkeypatch.setattr(package_module.os, 'rename', fail)
    with pytest.raises(OSError, match='publication failure'):
        export_dataset_package(source, c.batch.store, target, c.current_user)
    assert not target.exists() and not companion_path(target).exists()


def test_save_reload_and_relocation_keep_pipeline_identity_without_dataset_locator(tmp_path):
    _, package, imported, options = exported(tmp_path)
    before = inventory(package.root)
    document, config = ExperimentDocument.load(imported)
    state = ExperimentState(config); state.configure_preparation(options)
    state.set_training_settings(replace(read_single_model_pipeline(state.pipeline)[2], fold=3))
    saved = document.save(state.configuration)
    again, restored = ExperimentDocument.load(imported)
    assert again.experiment_id == saved.experiment_id and restored == state.configuration
    raw = saved.path.read_text()
    assert str(imported.path) not in raw and 'interpreter' not in raw
    moved = tmp_path / 'relocated'; moved.mkdir()
    shutil.copytree(imported.path, moved / imported.path.name)
    shutil.copyfile(saved.path, moved / saved.path.name)
    relocated = import_portable_dataset(moved / imported.path.name)
    relocated_doc, relocated_config = ExperimentDocument.load(relocated)
    assert relocated_doc.experiment_id == saved.experiment_id
    assert relocated_config.pipeline == state.pipeline and relocated_config.dataset.path != imported.path
    assert inventory(package.root) == before


@pytest.mark.parametrize('field,value', [('revision', 99), ('manifest_sha256', '0' * 64),
                                         ('content_sha256', '0' * 64), ('package_schema_version', True)])
def test_companion_rejects_wrong_dataset_binding(tmp_path, field, value):
    _, _, imported, _ = exported(tmp_path)
    path = companion_path(imported.path); record = json.loads(path.read_bytes())
    record['dataset'][field] = value; path.write_text(json.dumps(record))
    with pytest.raises(ValueError, match='different Dataset'):
        ExperimentDocument.load(imported)


def test_save_does_not_replace_external_edits_or_unsupported_file(tmp_path):
    _, _, imported, options = exported(tmp_path)
    document, config = ExperimentDocument.load(imported)
    document.path.write_text('external edit')
    with pytest.raises(ValueError, match='outside this session'):
        document.save(config)
    assert document.path.read_text() == 'external edit'
    with pytest.raises(ValueError):
        ExperimentDocument.load(imported)


def test_older_dataset_can_create_its_companion_without_batch_or_reexport(tmp_path):
    c, package, imported, options = exported(tmp_path)
    companion_path(package.root).unlink()
    before = inventory(package.root)
    document, config = ExperimentDocument.load(imported)
    assert document.file_sha256 is None and config.preparation is None
    c.batch.store = None  # No live workspace is used by preparation or persistence.
    validate_preparation(imported, options)
    state = ExperimentState(config); state.configure_preparation(options)
    saved = document.save(state.configuration)
    assert saved.path.is_file() and inventory(package.root) == before


@pytest.mark.parametrize('kwargs,match', [({'duplicate_image': True}, 'Duplicate decoded'),
    ({'duplicate_mask': True}, 'Duplicate decoded'), ({'groups': ['one'] * 4}, 'cannot cross'),
    ({'partial': True}, 'Missing/partial')])
def test_independent_review_preserves_leakage_and_reference_safeguards(tmp_path, kwargs, match):
    _, _, imported, options = exported(tmp_path, **kwargs)
    with pytest.raises(ValueError, match=match):
        validate_preparation(imported, options)


def test_proposals_are_deterministic_grouped_and_do_not_modify_input(tmp_path):
    _, _, imported, _ = exported(tmp_path, groups=['same', 'same', 'b', 'c'])
    snapshot = imported.snapshot; assignment = propose_partitions(snapshot, 42)
    assert assignment[snapshot.cases[0].case_id] == assignment[snapshot.cases[1].case_id]
    assert assignment == propose_partitions(replace(snapshot, cases=tuple(reversed(snapshot.cases))), 42)
    assert set(assignment.values()) == {'train', 'validation'}


def test_runtime_revalidates_saved_mapping_before_creating_output(tmp_path):
    _, _, imported, options = exported(tmp_path, duplicate_image=True)
    state = ExperimentState(); state.set_dataset(imported); state.configure_preparation(options)
    with pytest.raises(ValueError, match='Duplicate decoded'):
        NNUNetBackendAdapter().materialize(imported, state.pipeline)
    assert not Path(options.output_directory).exists()


def test_reapplying_preparation_preserves_training_settings_and_failed_commit_is_atomic(tmp_path):
    _, _, imported, options = exported(tmp_path)
    state = ExperimentState(); state.set_dataset(imported); state.configure_preparation(options)
    settings = replace(read_single_model_pipeline(state.pipeline)[2], fold=3, trainer='nnUNetTrainer_1epoch')
    state.set_training_settings(settings)
    state.configure_preparation(replace(options, seed=19))
    assert read_single_model_pipeline(state.pipeline)[2] == settings
    before = state.configuration
    outside = replace(options.cases[0], case_id='case-not-in-this-dataset')
    with pytest.raises(ValueError, match='outside this Dataset'):
        state.configure_preparation(replace(options, cases=(outside, *options.cases[1:])))
    assert state.configuration is before


def test_ui_import_apply_autosave_reopen_without_batch_and_no_batch_experiment_button(app, viewer, tmp_path, monkeypatch):  # noqa: F811
    _, _, imported, options = exported(tmp_path)
    assert viewer.controller.batch.store is None
    warnings = []
    monkeypatch.setattr(QMessageBox, 'warning', lambda *args: warnings.append(args[-1]))
    monkeypatch.setattr(ui, 'run_batch_task', lambda parent, message, operation, **kw: operation(None))
    monkeypatch.setattr(editor_ui, 'run_batch_task', lambda parent, message, operation, **kw: operation(None))
    from test_train_02a import _runtime
    from piriview.ai.training.service import TrainingExecutionService
    dialog = ui.AIExperimentDialog(execution_service=TrainingExecutionService(_runtime(tmp_path)))
    try:
        dialog.load_dataset(imported.path)
        assert dialog.dataset_view.document is not None and dialog.state.configuration.preparation is None
        editor = dialog.preprocessing_view.editor
        assert not dialog.state.experiments
        dialog.dataset_view.begin_experiment('Baseline')
        editor.refresh_from_state(); editor.k.setValue(2); editor.apply()
        assert not warnings and dialog.state.pipeline is not None
        dialog.training_setup_view.fold.setValue(1)
        assert dialog.training_setup_view.save_settings()
        from piriview.ai.experiments.collection import DatasetExperimentsDocument
        _, entries, selected = DatasetExperimentsDocument.load(dialog.state.dataset)
        restored = next(e.configuration for e in entries if e.experiment_id == selected)
        assert restored.pipeline == dialog.state.pipeline
        assert read_single_model_pipeline(restored.pipeline)[2].fold == 1
        assert viewer.controller.batch.store is None
        viewer.batch_actions.show()
        assert not any(button.text() == 'AI experiment…'
                       for button in viewer.batch_actions.dialog.findChildren(QPushButton))
    finally:
        dialog.deleteLater(); app.processEvents()


def test_malformed_companion_import_keeps_previous_state_and_configuration(app, tmp_path, monkeypatch):  # noqa: F811
    _, _, imported, options = exported(tmp_path)
    monkeypatch.setattr(ui, 'run_batch_task', lambda parent, message, operation, **kw: operation(None))
    warnings = []; monkeypatch.setattr(QMessageBox, 'warning', lambda *args: warnings.append(args[-1]))
    dialog = ui.AIExperimentDialog()
    try:
        dialog.load_dataset(imported.path); previous = dialog.state.configuration
        companion_path(imported.path).write_text('{}')
        dialog.load_dataset(imported.path)
        assert warnings and dialog.state.configuration is previous
    finally:
        dialog.deleteLater(); app.processEvents()
