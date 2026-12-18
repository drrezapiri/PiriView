import hashlib
import json

import pytest

from external_nnunet_fixture import TRAINER, folder, register_synthetic
from piriview.ai.builder import single_component_workflow
from piriview.ai.external_nnunet import candidate_paths, discover, prepare_external
from piriview.ai.registry import LocalModelRegistry
from piriview.ai.runtime.qualification import review_model
from piriview.ai.runtime.model_worker import check_checkpoint
from piriview.ai.workflows import LocalWorkflowRegistry
from piriview.ai.runtime.workflow import review_workflow


@pytest.mark.parametrize("standard", [False, True])
def test_paused_folder_parent_and_managed_reimport(tmp_path, standard):
    root = folder(tmp_path, standard)
    result = discover(root)
    assert result == discover(root.parent)
    assert list(result.folds["0"]) == ["checkpoint_best.pth", "checkpoint_latest.pth"]
    registry = LocalModelRegistry(tmp_path/"app")
    choice = {"0": "checkpoint_best.pth"}
    entry = register_synthetic(registry, result, choice)
    assert register_synthetic(registry, result, choice).install_id == entry.install_id
    assert not (root/"model.json").exists()
    assert sorted(p.name for p in entry.managed_path.rglob("*") if p.is_file()) == [
        "checkpoint_best.pth", "dataset.json", "evidence.json", "model.json", "plans.json", "source-model.json"]
    assert registry.verify_integrity(entry.install_id).integrity.value == "verified"
    package = registry.load_record(entry.install_id)
    c = package.components[0]
    assert c.inputs[0].spatial_dimensions == c.outputs[0].spatial_dimensions == 3
    assert c.adapter.settings["configuration"] == "2d" and c.adapter.settings["trainer"] == TRAINER
    for a in c.artifacts:
        assert hashlib.sha256((root/a.path).read_bytes()).hexdigest() == a.sha256
    wf = single_component_workflow(package, workflow_id="lungs", display_name="Lungs")
    workflows = LocalWorkflowRegistry(tmp_path/"app", registry)
    saved = workflows.register(wf)
    assert review_workflow(workflows, saved.workflow_id, saved.revision).models
    later = register_synthetic(registry, result, {"0": "checkpoint_latest.pth"})
    assert later.install_id != entry.install_id
    (entry.managed_path/"fold_0"/"checkpoint_best.pth").write_bytes(b"corrupt")
    with pytest.raises(ValueError):
        review_model(registry, entry.install_id, "model")


def test_multi_fold_preferences_and_distinct_names(tmp_path):
    root = folder(tmp_path)
    (root/"fold_1").mkdir()
    (root/"fold_1"/"checkpoint_final.pth").write_bytes(b"synthetic final")
    (root/"fold_1"/"checkpoint_best.pth").write_bytes(b"synthetic best")
    result = discover(root)
    choices = {f: next(iter(files)) for f, files in result.folds.items()}
    assert choices == {"0": "checkpoint_best.pth", "1": "checkpoint_final.pth"}
    registry = LocalModelRegistry(tmp_path/"app")
    entry = register_synthetic(registry, result, choices)
    review = review_model(registry, entry.install_id, "model")
    assert review.description["component"]["adapter"]["checkpoint_names"] == choices


@pytest.mark.parametrize('damage', ['ambiguous', 'metadata', 'plans', 'trainer', 'architecture', 'dimension',
                                     'multi-channel', 'missing', 'links', 'empty', 'changed', 'metadata-changed', 'cancel'])
def test_reject_incompatible_or_changed_files_atomically(tmp_path, damage):
    root = folder(tmp_path)
    registry = LocalModelRegistry(tmp_path/"app")
    reviewed = discover(root)
    weights = root/"fold_0"/"checkpoint_best.pth"
    plans = reviewed.plans
    config = plans["configurations"]["2d"]
    if damage == 'ambiguous':
        other = root.parent/'nnUNetTrainer__nnUNetPlans_4GB__2d'
        other.mkdir()
        (other/'plans.json').write_text('{}')
    elif damage == 'metadata':
        (root/'dataset.json').write_text('[]')
    elif damage == 'plans':
        plans['plans_name'] = 'other'
    elif damage == 'trainer':
        root = root.rename(root.with_name(root.name.replace(TRAINER, 'CustomTrainer')))
    elif damage == 'architecture':
        config['architecture']['network_class_name'] = 'external.Custom'
    elif damage == 'dimension':
        config['architecture']['arch_kwargs']['conv_op'] = 'torch.nn.modules.conv.Conv3d'
    elif damage == 'multi-channel':
        (root/'dataset.json').write_text(json.dumps(dict(reviewed.dataset, channel_names={'0': 'CT','1': 'MR'})))
    elif damage == 'missing':
        weights.unlink()
        (root/'fold_0'/'checkpoint_latest.pth').unlink()
    elif damage == 'links':
        # A directory in place of a checkpoint is never an artifact.
        weights.unlink()
        weights.mkdir()
    elif damage == 'empty':
        weights.write_bytes(b'')
    elif damage == 'changed':
        weights.write_bytes(b'new checkpoint bytes')
    elif damage == 'metadata-changed':
        (root/'dataset.json').write_text(json.dumps(dict(reviewed.dataset, numTraining=7)))
    if damage in ('plans','architecture','dimension'):
        (root/'plans.json').write_text(json.dumps(plans))
    with pytest.raises((ValueError, RuntimeError, OSError)):
        result = reviewed if damage in ('changed', 'metadata-changed', 'cancel') else discover(root.parent)
        register_synthetic(registry, result, {"0": "checkpoint_best.pth"}, lambda: damage == 'cancel')
    assert not registry.list_entries() and not (root/"model.json").exists()


def test_trainer_identity_and_original_checkpoint_binding(tmp_path):
    root = folder(tmp_path)
    result = discover(root)
    comp = result.component({'0': 'checkpoint_best.pth'}, []).to_dict()
    args = dict(fold=0, configuration='2d', plans=result.plans, dataset_json=result.dataset)
    ck = dict(trainer_name=TRAINER, init_args=args, network_weights={'layer': 1})
    assert check_checkpoint(ck, comp, result.plans, result.dataset)[0] == ck['network_weights']
    for bad in (dict(ck, trainer_name='nnUNetTrainer'), dict(ck, trainer_name='Custom'),
                dict(ck, init_args=dict(args, fold=1)), dict(ck, init_args=dict(args, configuration='3d_fullres')),
                dict(ck, init_args=dict(args, plans={})), dict(ck, init_args=dict(args, dataset_json={}))):
        with pytest.raises(ValueError):
            check_checkpoint(bad, comp, result.plans, result.dataset)


@pytest.mark.parametrize('config_name', ['3d_fullres', '3d_lowres'])
def test_standalone_3d_stock_result_with_only_latest(tmp_path, config_name):
    root = folder(tmp_path)
    plans = json.loads((root/'plans.json').read_text())
    config = plans['configurations'].pop('2d')
    config.update(spacing=[2., 1., 1.], patch_size=[8, 16, 16])
    kwargs = config['architecture']['arch_kwargs']
    kwargs.update(conv_op='torch.nn.modules.conv.Conv3d', norm_op='torch.nn.modules.instancenorm.InstanceNorm3d',
                  kernel_sizes=[[3, 3, 3]]*3, strides=[[1, 1, 1], [2, 2, 2], [2, 2, 2]])
    plans['configurations'][config_name] = config
    (root/'plans.json').write_text(json.dumps(plans))
    root = root.rename(root.with_name('nnUNetTrainer__nnUNetPlans_4GB__' + config_name))
    (root/'fold_0'/'checkpoint_best.pth').unlink()
    result = discover(root)
    assert result.configuration == config_name
    assert list(result.folds['0']) == ['checkpoint_latest.pth']
    registry = LocalModelRegistry(tmp_path/'app')
    installed = register_synthetic(registry, result, {'0': 'checkpoint_latest.pth'})
    assert review_model(registry, installed.install_id, 'model').description['component']['adapter']['trainer'] == 'nnUNetTrainer'


def test_resume_creates_distinct_version_and_cancellation_preserves_first_copy(tmp_path):
    root = folder(tmp_path)
    choice = {'0': 'checkpoint_best.pth'}
    registry = LocalModelRegistry(tmp_path/'app')
    first = register_synthetic(registry, discover(root), choice)
    original = (first.managed_path/'fold_0'/choice['0']).read_bytes()
    (root/'fold_0'/choice['0']).write_bytes(b'newly saved best checkpoint')
    reviewed = discover(root)
    with pytest.raises(RuntimeError, match='cancelled'):
        register_synthetic(registry, reviewed, choice, lambda: True)
    second = register_synthetic(registry, reviewed, choice)
    assert first.package_id == second.package_id and first.model_version != second.model_version
    assert (first.managed_path/'fold_0'/choice['0']).read_bytes() == original


def test_dataset_choices_direct_fold_and_draft_version_conflict(tmp_path):
    import shutil
    from piriview.ai.experiments.registry_sections import SECTIONS
    root = folder(tmp_path)
    other = root.parent / 'nnUNetTrainer__nnUNetPlans_4GB__2d'
    shutil.copytree(root, other)
    assert set(candidate_paths(root.parent)) == {root, other}
    assert discover(other).trainer == 'nnUNetTrainer'
    second_fold = root/'fold_1'
    shutil.copytree(root/'fold_0', second_fold)
    assert list(discover(second_fold).folds) == ['1']
    result = discover(root)
    registry = LocalModelRegistry(tmp_path/'app')
    (root/'fold_0'/'validation').mkdir()
    (root/'fold_0'/'validation'/'summary.json').write_text(json.dumps(
        dict(foreground_mean={'Dice': .76}, metric_per_case=[dict(filename='DO_NOT_COPY_CASE_NAME')])))
    c = prepare_external(registry, result, {'0': 'checkpoint_best.pth'})
    metadata = c.technical_metadata()
    assert metadata['validation']['folds'][0]['metrics'] == {'Dice': .76}
    assert 'independent' in metadata['validation']['coverage'].lower()
    assert 'DO_NOT_COPY_CASE_NAME' not in json.dumps(metadata)
    draft = c.draft(registry)
    assert draft['fields']['authors'] == draft['fields']['intended_use'] == ''
    with pytest.raises(ValueError, match='Required to register'):
        c.register(registry, draft, metadata, lambda: False)
    draft['fields'].update(name='My lung model', version='pilot-1', authors='Owner, Collaborator',
                           institution='Research group', intended_use='Lung research', license='Draft value')
    draft['registry_inclusion'] = {'license': False}
    c.save_draft(registry, draft)
    reopened = LocalModelRegistry(tmp_path/'app')
    assert not reopened.list_entries() and c.draft(reopened) == draft
    entry = c.register(reopened, draft, metadata, lambda: False)
    package = reopened.load_record(entry.install_id)
    assert package.display_name == 'My lung model' and package.model_version == 'pilot-1'
    assert package.publisher_card.authors == ('Owner', 'Collaborator') and package.publisher_card.license is None
    assert package.registry_metadata.source_type == 'external_nnunet'
    assert all(package.registry_metadata.details['registry_inclusion'][s.section_id] for s in SECTIONS if s.mandatory)
    draft['fields']['authors'] = 'Other owner'
    with pytest.raises(RuntimeError, match='version|conflict|different'):
        c.register(reopened, draft, metadata, lambda: False)
    shutil.rmtree(root)
    assert review_model(reopened, entry.install_id, 'model').description['engine_id'] == 'local_nnunet'


def test_open_dicom_direct_model_review_accept_and_project(tmp_path, monkeypatch):
    """Application path using the existing worker double. CI also runs genuine weights."""
    import numpy as np
    import pydicom
    from test_ai_adoption import USER
    from test_ai_prediction import PredictionProcess
    from test_ai_runtime import wait
    from test_mpr_dicom import write_spatial_series
    from piriview.ai.execution.adoption import prepare_adoption
    from piriview.ai.runtime import RuntimeJobService, service as runtime
    from piriview.ai.runtime.prediction import PredictionInput
    from piriview.app.controller import ViewerController
    from piriview.core.provenance import Attribution
    from piriview.imaging.service import ImagingService
    from piriview.navigation import NavigationService
    from piriview.project.model import ProjectDocument
    from piriview.project.serializer import ProjectSerializer
    from piriview.segmentation.service import SegmentationService

    dcm = tmp_path/'images'
    source_id = write_spatial_series(dcm)
    for path in dcm.iterdir():
        ds = pydicom.dcmread(path)
        ds.RescaleIntercept = -256
        ds.save_as(path, enforce_file_format=True)
    imaging = ImagingService()
    imaging.discover_dicom_folder(dcm)
    imaging.load_series(source_id)
    snapshot = imaging.acquire_quantitative_snapshot(source_id, imaging.catalog_revision)
    owner = ViewerController(NavigationService(), imaging, user=USER, segmentation=SegmentationService())
    registry = LocalModelRegistry(tmp_path/'app')
    result = discover(folder(tmp_path))
    entry = register_synthetic(registry, result, {'0': 'checkpoint_best.pth'})

    class SyntheticResponse(PredictionProcess):
        mode, hook = 'success', None

        def __init__(self, argv, cwd, env, **limits):
            super().__init__(argv, cwd, env, **limits)
            output = cwd/'result.json'
            evidence = json.loads(output.read_text())
            evidence['smoke'].update(trainer=TRAINER, output_shape=[1, 3, 16, 16])
            output.write_text(json.dumps(evidence))

    monkeypatch.setattr(runtime, 'OwnedProcess', SyntheticResponse)
    service = RuntimeJobService(tmp_path/'app', USER.user_id)
    try:
        executable = tmp_path/'python.exe'
        executable.write_bytes(b'synthetic trusted interpreter')
        service.configure(executable, trusted=True)
        review = review_model(registry, entry.install_id, 'model')
        source = PredictionInput(snapshot, service.prediction_epoch, None, True)
        job = wait(service, service.submit_prediction(registry, review, source, trusted=True,
                   expected_config=service.configuration(), initiated_by=Attribution.capture(USER)))
        assert job.state == 'succeeded', job.message
        pending = service.pending_predictions(job.job_id)
        assert not owner.segmentation.maps() and pending[0].labels.coverage == 'full_volume'
        prepared = prepare_adoption(pending, Attribution.capture(USER), owner.segmentation.revision)
        identity, = owner.accept_ai_predictions(service, prepared)
        accepted = owner.segmentation.get(identity)
        assert accepted.prediction_provenance.source_id == source_id
        np.testing.assert_array_equal(accepted.values, snapshot.values > 0)
        np.testing.assert_array_equal(accepted.affine, np.asarray(snapshot.affine).reshape(4, 4))
        project = tmp_path/'synthetic.piriview'
        ProjectSerializer.save(ProjectDocument(masks=(accepted,)), project)
        restored, = ProjectSerializer.load(project).masks
        assert restored.prediction_provenance == accepted.prediction_provenance
    finally:
        service.shutdown()
