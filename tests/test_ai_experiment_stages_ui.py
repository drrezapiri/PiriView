"""TRAIN-00D navigation and coherent preparation views, without execution."""
from dataclasses import replace
import os
from pathlib import Path
import subprocess
import sys

from PySide6.QtWidgets import QMessageBox
import pytest

from piriview.ai.experiments import (ExperimentConfiguration, ExperimentState,
                                   import_portable_dataset)
from piriview.batch.package import export_dataset_package
from piriview.ui import ai_experiment as ui
from test_batch_experiment import dataset
from test_ai_pipeline import branching
from test_import_ui import app  # noqa: F401 -- pytest fixture


STAGES = ('Dataset', 'Experiments', 'Preprocessing', 'Training Setup', 'Augmentation', 'Run', 'Results', 'Models')


def test_navigation_and_existing_preparation_ui_preserve_optional_pipeline(app, prepared_input):  # noqa: F811
    imported, options = prepared_input
    pipeline = branching()
    state = ExperimentState(ExperimentConfiguration(imported, options, pipeline))
    dialog = ui.AIExperimentDialog(state=state)
    try:
        for index in (6, 0, 3, 4, 5, 1, 2):
            dialog.tabs.setCurrentIndex(index)
            assert all(view.state is state for _, view in dialog.stage_views)
            assert state.pipeline is pipeline and state.dataset is imported
        dialog.training_setup_view.seed.setValue(29)
        assert state.configuration.preparation.seed == 17
        assert state.pipeline is pipeline and state.dataset is imported
        assert pipeline.get_stage('prep.main').configuration.normalization == 'none'
        assert options.seed == 17
    finally:
        dialog.deleteLater(); app.processEvents()


@pytest.fixture
def prepared_input(tmp_path):
    controller, path, _, options = dataset(tmp_path, count=2)
    package = export_dataset_package(path, controller.batch.store,
                                    tmp_path / 'portable', controller.current_user)
    imported = import_portable_dataset(package.root)
    options = replace(options, seed=17, device='cuda:0', recipe=replace(options.recipe,
        normalization='training_zscore', augmentation='training_mirror'))
    return imported, options


def test_empty_stages_share_one_owner_and_navigation_performs_no_work(app, monkeypatch):  # noqa: F811
    state = ExperimentState()
    configuration = state.configuration
    def forbidden(*args, **kwargs):
        pytest.fail('Stage navigation must not import, verify or execute data')
    monkeypatch.setattr(ui, 'run_batch_task', forbidden)
    dialog = ui.AIExperimentDialog(state=state)
    try:
        assert tuple(dialog.tabs.tabText(i) for i in range(dialog.tabs.count())) == STAGES
        assert dialog.tabs.accessibleName() == 'AI Experiment stages'
        for index in (6, 3, 1, 5, 2, 4, 0, 3):
            dialog.tabs.setCurrentIndex(index)
            assert dialog.state is state and state.configuration is configuration
            assert all(view.state is state for _, view in dialog.stage_views)
        assert dialog.preprocessing_view.settings.isHidden()
        assert dialog.training_setup_view.settings.isHidden()
        for _, view in dialog.stage_views[4:5]:
            assert not view.save_button.isEnabled()
            assert not view.mode.isEnabled()
        assert not dialog.candidate_view.add.isEnabled()
        assert dialog.results_view.table.rowCount() == 0
        assert not dialog.run_view.start_button.isEnabled()
        assert not dialog.run_view.cancel_button.isEnabled()
        assert state.configuration.preparation is None
    finally:
        dialog.deleteLater(); app.processEvents()


def test_preparation_edits_commit_to_owner_and_refresh_sibling_views(app, prepared_input):  # noqa: F811
    imported, options = prepared_input
    initial = ExperimentConfiguration(imported, options)
    state = ExperimentState(initial)
    from piriview.ai.engine import AIEngineCapabilities, AIComputeDevice
    from piriview.ai.training.service import TrainingJobSnapshot
    class Execution:
        def capabilities(self, pipeline):
            return AIEngineCapabilities(True, (AIComputeDevice('cuda:0', 'Test GPU'),), True)
        def snapshot(self): return TrainingJobSnapshot()
    dialog = ui.AIExperimentDialog(state=state, execution_service=Execution())
    try:
        assert state.configuration is initial  # Rendering must not overwrite committed values.
        preprocessing = dialog.preprocessing_view
        setup = dialog.training_setup_view
        assert preprocessing.normalization.currentData() == 'training_zscore'
        assert setup.seed.value() == 17 and setup.device.currentData() == 'cuda' and setup.cuda_device.currentData() == 'cuda:0'
        dialog.tabs.setCurrentIndex(2)
        setup.seed.setValue(2**31 - 1)
        setup.device.setCurrentIndex(setup.device.findData('cpu'))
        assert state.configuration.preparation.seed == 17
        assert 'Engine default' in dialog.augmentation_view.declaration.text()
        dialog.tabs.setCurrentIndex(1)
        preprocessing.normalization.setCurrentIndex(preprocessing.normalization.findData('none'))
        committed = state.configuration
        assert committed.dataset is imported and committed.preparation.cases is options.cases
        assert committed.preparation.recipe.normalization == 'none'
        assert committed.preparation.recipe.augmentation == 'training_mirror'
        assert committed.preparation.device == 'cuda:0'
        for index in (6, 0, 3, 4, 5, 1, 2):
            dialog.tabs.setCurrentIndex(index)
            assert state.configuration is committed and dialog.dataset is imported
        assert setup.seed.value() == 17
        assert options.seed == 17 and options.recipe.normalization == 'training_zscore'
        assert not Path(options.output_directory).exists()
    finally:
        dialog.deleteLater(); app.processEvents()


def test_dataset_import_updates_all_stages_without_inventing_preparation(app, prepared_input, tmp_path, monkeypatch):  # noqa: F811
    imported, _ = prepared_input
    state = ExperimentState()
    dialog = ui.AIExperimentDialog(state=state)
    monkeypatch.setattr(ui, 'run_batch_task', lambda parent, message, operation, **kw: operation(None))
    warnings = []
    monkeypatch.setattr(QMessageBox, 'warning', lambda *args: warnings.append(args[-1]))
    try:
        dialog.load_dataset(imported.path)
        loaded = state.configuration
        assert loaded.preparation is None
        assert dialog.table.rowCount() == len(imported.snapshot.cases)
        assert '2 cases' in dialog.identity.text()
        for _, view in dialog.stage_views[1:6]:
            assert imported.snapshot.dataset_id in view.input_summary.text()
        dialog.table.setCurrentCell(1, 0)
        dialog.tabs.setCurrentIndex(4)
        dialog.tabs.setCurrentIndex(0)
        assert dialog.table.currentRow() == 1  # Inspection selection survives navigation.
        dialog.load_dataset(tmp_path / 'missing')
        assert warnings and state.configuration is loaded
        dialog.verify_dataset()
        assert state.configuration is loaded
        assert 'Dataset verified' in dialog.status.text()
        dialog.tabs.setCurrentIndex(2)
        assert dialog.training_setup_view.settings.isHidden()
    finally:
        dialog.deleteLater(); app.processEvents()


def test_navigation_reads_external_updates_and_input_clear_disables_edits(app, prepared_input):  # noqa: F811
    imported, options = prepared_input
    state = ExperimentState(ExperimentConfiguration(imported, options))
    dialog = ui.AIExperimentDialog(state=state)
    try:
        state.set_preparation(replace(options, seed=31, device='cpu'))
        committed = state.configuration
        dialog.tabs.setCurrentIndex(2)
        assert dialog.training_setup_view.seed.value() == 31
        assert state.configuration is committed
        state.set_dataset(None)
        cleared = state.configuration
        dialog.tabs.setCurrentIndex(0)
        assert dialog.dataset is None and dialog.table.rowCount() == 0
        assert dialog.training_setup_view.settings.isHidden()
        assert dialog.preprocessing_view.normalization.currentIndex() == -1
        assert 'Engine default' in dialog.augmentation_view.declaration.text()
        dialog.training_setup_view.seed.setValue(19)
        assert state.configuration is cleared and cleared.preparation is None
    finally:
        dialog.deleteLater(); app.processEvents()


def test_workspace_construction_and_augmentation_require_no_batch_viewer_or_runtime():
    script = '''
import importlib.abc
import sys
class Guard(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        forbidden = ('piriview.app', 'piriview.batch', 'piriview.ai.runtime',
                     'piriview.ui.main_window', 'piriview.ui.segmentation_controls',
                     'piriview.ui.batch_workspace', 'torch', 'nnunetv2')
        if any(fullname == name or fullname.startswith(name + '.') for name in forbidden):
            raise AssertionError('Forbidden stage construction dependency: ' + fullname)
sys.meta_path.insert(0, Guard())
from PySide6.QtWidgets import QApplication
from piriview.ui.ai_experiment import AIExperimentDialog
app = QApplication([])
dialog = AIExperimentDialog()
assert dialog.tabs.count() == 8
for i in range(8):
    dialog.tabs.setCurrentIndex(i)
assert all(view.state is dialog.state for _, view in dialog.stage_views)
assert dialog.state.configuration.preparation is None
dialog.close()
'''
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen')
    env['PYTHONPATH'] = str(Path(__file__).resolve().parents[1] / 'src') + os.pathsep + env.get('PYTHONPATH', '')
    result = subprocess.run([sys.executable, '-c', script], env=env,
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
