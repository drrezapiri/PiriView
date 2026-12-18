"""Source-based patient groups and optional Dataset completeness declarations."""
from dataclasses import replace
from pathlib import Path
import json

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog

from test_batch import setup_batch, register
from test_batch_experiment import dataset
from test_file_import import write_nifti
from test_import_ui import app, viewer  # noqa: F401 -- fixtures

from piriview.ai.contracts import TargetCompleteness, DatasetInputConfiguration
from piriview.ai.contracts.preparation import ExperimentOptions
from piriview.ai.experiments import ExperimentState, import_portable_dataset
from piriview.ai.experiments.document import ExperimentDocument
from piriview.ai.experiments.preparation import validate_preparation
from piriview.ai.training.nnunet import NNUNetBackendAdapter
from piriview.ai.training.pipeline import read_single_model_pipeline
from piriview.app.batch_items import BatchItemsSession
from piriview.batch.dataset import DatasetCaseSelection, load_dataset_snapshot
from piriview.batch.storage import BatchStore
from piriview.ui import batch_workspace as batch_ui
from piriview.ui.ai_experiment import AIExperimentDialog


def undeclared_dataset(tmp_path, **kwargs):
    c, _, _, options = dataset(tmp_path, **kwargs)
    selections = tuple(DatasetCaseSelection(case.case_id) for case in c.batch.store.catalogue.cases)
    versions = c.batch.create_dataset(selections, tmp_path / 'Input.piridataset', 'input', 'Input')
    package = versions.publish(c.batch.store)
    imported = import_portable_dataset(package.root)
    return c, imported, replace(options, recipe=replace(options.recipe, normalization='training_zscore'))


def test_add_items_uses_primary_image_stem_without_changing_case_name(tmp_path):
    c = setup_batch(tmp_path, labels=())
    image = write_nifti(tmp_path / 'Demo_CT-X0078_0000.nii.gz',
                        np.arange(60, dtype=np.float32).reshape(3, 4, 5))
    session = BatchItemsSession(c.batch, c.scan_import([image]))
    created, errors = session.add_ready()
    assert not errors and len(created) == 1
    assert created[0].name == image.name and created[0].patient_id == 'Demo_CT-X0078'
    reopened = BatchStore.open(c.batch.store.path, user=c.current_user)
    assert reopened.catalogue.case(created[0].case_id).patient_id == 'Demo_CT-X0078'


def test_fill_missing_groups_preserves_existing_ids_checkpoints_and_case_names(tmp_path):
    c = setup_batch(tmp_path)
    cases = [register(c, tmp_path, i) for i in range(3)]
    store = c.batch.store
    for case in cases:
        store.update_case(case.case_id, name=case.name, patient_id='')
    store.update_case(cases[1].case_id, name=cases[1].name, patient_id='SharedPatient')
    suggestions = c.batch.missing_patient_group_suggestions([case.case_id for case in cases])
    assert [key for key, _, _ in suggestions] == [cases[0].case_id, cases[2].case_id]
    original = {case.case_id: (case.name, store.case_path(case.case_id).read_bytes()) for case in cases}
    store.fill_missing_patient_groups({key: value for key, _, value in suggestions})
    assert store.catalogue.case(cases[1].case_id).patient_id == 'SharedPatient'
    assert store.catalogue.case(cases[0].case_id).patient_id == 'case-0'
    assert store.catalogue.case(cases[2].case_id).patient_id == 'case-2'
    for key, (name, raw) in original.items():
        assert store.catalogue.case(key).name == name and store.case_path(key).read_bytes() == raw
    before = store.path.read_bytes()
    with pytest.raises(ValueError, match='changed during review'):
        store.fill_missing_patient_groups({cases[0].case_id: 'Overwrite', cases[2].case_id: 'Other'})
    assert store.path.read_bytes() == before


def test_bulk_group_ui_uses_checked_cases_and_review_before_applying(viewer, app, tmp_path, monkeypatch):  # noqa: F811
    from test_batch_ui import populate_batch
    cases = populate_batch(viewer, tmp_path)
    for case in cases:
        viewer.controller.batch.store.update_case(case.case_id, name=case.name, patient_id='')
    actions = viewer.batch_actions; actions.show(); w = actions.dialog
    for i in range(2):
        w.table.topLevelItem(i).setCheckState(0, Qt.CheckState.Checked)
    original_names = [case.name for case in cases]
    monkeypatch.setattr(batch_ui, 'run_batch_task', lambda parent, message, operation, **kw: operation(None))
    monkeypatch.setattr(batch_ui.Form, 'exec', lambda self: QDialog.DialogCode.Accepted)
    w.suggest_patient_groups()
    updated = actions.batch.store.catalogue.cases
    assert all(updated[i].patient_id for i in range(2))
    assert [case.name for case in updated] == original_names


def test_dataset_default_keeps_completeness_undeclared_for_positive_and_empty_masks(tmp_path):
    _, imported, _ = undeclared_dataset(tmp_path, negative=(1,))
    assert all(case.targets['labels'].completeness is TargetCompleteness.UNSPECIFIED
               for case in imported.snapshot.cases)
    assert all(case.targets['labels'].coverage == 'completeness_not_declared'
               for case in imported.snapshot.cases)
    assert load_dataset_snapshot(imported.path / 'dataset.piridataset.json') == imported.snapshot


def test_legacy_reference_review_metadata_roundtrips_without_removed_checkbox(tmp_path):
    _, imported, options = undeclared_dataset(tmp_path, negative=(1,))
    # Accepted TRAIN-02C removed ceremonial completeness confirmations. The
    # legacy flag still roundtrips, while real partial/prediction guards remain.
    assert validate_preparation(imported, options) is options
    reviewed = replace(options, undeclared_references_reviewed=True)
    assert validate_preparation(imported, reviewed) is reviewed
    state = ExperimentState(); state.set_dataset(imported); state.configure_preparation(reviewed)
    binding, _, _ = read_single_model_pipeline(state.pipeline)
    assert binding.undeclared_references_reviewed is True
    assert DatasetInputConfiguration.from_dict(binding.to_dict()) == binding
    document, _ = ExperimentDocument.load(imported)
    document.save(state.configuration)
    _, restored = ExperimentDocument.load(imported)
    assert restored == state.configuration
    workspace = NNUNetBackendAdapter().materialize(imported, state.pipeline)
    assert len(workspace.train_cases) == 1 and len(workspace.validation_cases) == 1


def test_backend_cannot_bypass_known_partial_reference_rejection(tmp_path):
    from test_train_dataset_companion import exported
    _, _, imported, options = exported(tmp_path, partial=True)
    state = ExperimentState(); state.set_dataset(imported); state.configure_preparation(options)
    with pytest.raises(ValueError, match='partial annotations'):
        NNUNetBackendAdapter().materialize(imported, state.pipeline)
    assert not Path(options.output_directory).exists()


def test_legacy_options_default_to_no_new_assumption_and_validate_boolean(tmp_path):
    _, _, options = undeclared_dataset(tmp_path)
    raw = json.loads(json.dumps(options.to_dict()))
    assert 'undeclared_references_reviewed' not in raw
    assert ExperimentOptions.from_dict(raw) == options
    for value in (1, 'true', None):
        with pytest.raises(ValueError, match='boolean'):
            ExperimentOptions.from_dict({**raw, 'undeclared_references_reviewed': value})


def test_known_partial_annotations_cannot_be_overridden(tmp_path):
    from test_train_dataset_companion import exported
    _, _, imported, options = exported(tmp_path, partial=True)
    with pytest.raises(ValueError, match='partial annotations'):
        validate_preparation(imported, replace(options, undeclared_references_reviewed=True))


def test_partial_grid_evidence_survives_export_without_declarations(tmp_path):
    _, imported, _ = undeclared_dataset(tmp_path, partial=True, slices=True)
    assert all(case.targets['labels'].completeness is TargetCompleteness.PARTIAL
               for case in imported.snapshot.cases)


def test_image_only_export_is_missing_and_never_negative(tmp_path):
    from test_batch_f_integration import _case
    c, case = _case('image', tmp_path, None)
    selections = (DatasetCaseSelection(case.case_id),)
    versions = c.batch.create_dataset(selections, tmp_path / 'Missing.piridataset', 'missing', 'Missing')
    imported = import_portable_dataset(versions.publish(c.batch.store).root)
    target = imported.snapshot.cases[0].targets['labels']
    assert target.completeness is TargetCompleteness.MISSING and target.reference_id is None


def test_ai_editor_restores_saved_legacy_review_without_removed_control(app, tmp_path, monkeypatch):  # noqa: F811
    c, imported, options = undeclared_dataset(tmp_path)
    c.batch.store = None
    from piriview.ui import ai_experiment as ui
    monkeypatch.setattr(ui, 'run_batch_task', lambda parent, message, operation, **kw: operation(None))
    dialog = AIExperimentDialog()
    try:
        dialog.load_dataset(imported.path)
        editor = dialog.preprocessing_view.editor
        assert not hasattr(editor, "references_reviewed")
        dialog.dataset_view.begin_experiment('Legacy review metadata')
        experiment_id = dialog.state.selected_experiment_id
        reviewed = replace(options, undeclared_references_reviewed=True)
        dialog.state.configure_preparation(reviewed)
        dialog.configuration_changed()
        dialog.load_dataset(imported.path)
        assert not hasattr(editor, "references_reviewed")
        assert dialog.state.selected_experiment_id == experiment_id
        assert dialog.state.configuration.preparation.undeclared_references_reviewed
    finally:
        dialog.deleteLater(); app.processEvents()
