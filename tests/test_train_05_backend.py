"""Real pinned nnU-Net CPU API: 2D augmentation and whole-case native export."""
from copy import deepcopy
from types import SimpleNamespace
import threading

import numpy as np
import pytest

torch = pytest.importorskip('torch')
pytest.importorskip('nnunetv2')
from nnunetv2.inference.predict_from_raw_data import nnUNetPredictor
from nnunetv2.utilities.plans_handling.plans_handler import PlansManager
from test_train_03_backend import trainer, transform_kwargs
from test_train_05 import plans
from test_ai_prediction import source
from piriview.ai.runtime.prediction import stage_input
from piriview.ai.runtime import model_worker
from piriview.ai.training.augmentation import AugmentationConfiguration, Operation
from piriview.ai.training.nnunet_augmentation import configure_trainer, snapshot
from piriview.ai.training.nnunet_entry import run


@pytest.mark.parametrize('mode', ['engine_default', 'none', 'custom'])
def test_real_2d_native_and_saved_augmentation(mode):
    instance = trainer()
    instance.configuration_manager = SimpleNamespace(patch_size=(8, 8))
    configuration = AugmentationConfiguration(mode=mode, operations=(Operation('brightness', 1, {'multiplier': [2, 2]}),), seed_mode='explicit', seed=17)
    configure_trainer(instance, snapshot(configuration, 0))
    kwargs = transform_kwargs()
    kwargs.update(patch_size=(8, 8), mirror_axes=(0, 1), do_dummy_2d_data_aug=False)
    transforms = instance.get_training_transforms(**kwargs)
    image = torch.arange(100, dtype=torch.float32).reshape(1, 10, 10) / 100
    segmentation = torch.zeros((1, 10, 10), dtype=torch.int16)
    segmentation[:, 3:7, 3:7] = 1
    result = transforms(image=image, segmentation=segmentation)
    assert result['image'].shape == result['segmentation'].shape == (1, 8, 8)
    assert torch.isfinite(result['image']).all()
    assert set(torch.unique(result['segmentation']).tolist()) <= {0, 1}
    if mode != 'engine_default':
        assert 'GaussianNoiseTransform' not in repr(transforms.transform)
        assert torch.equal(result['image'], image[:, 1:9, 1:9] * (2 if mode == 'custom' else 1))
    else:
        assert 'GaussianNoiseTransform' in repr(transforms.transform)


@pytest.mark.parametrize('configuration', ['2d', '3d_lowres'])
def test_real_native_preprocess_ensemble_and_volume_export(tmp_path, monkeypatch, configuration):
    monkeypatch.setenv('nnUNet_compile', 'false')
    record = plans()
    record.update(foreground_intensity_properties_per_channel={'0': {}},
                  transpose_forward=[1, 0, 2], transpose_backward=[1, 0, 2])
    config = record['configurations'][configuration]
    config.update(use_mask_for_norm=[False], normalization_schemes=['ZScoreNormalization'])
    for kind in ('data', 'seg', 'probabilities'):
        config['resampling_fn_' + kind + '_kwargs'] = dict(is_seg=kind == 'seg', order=0 if kind == 'seg' else 1,
                                                          order_z=0, force_separate_z=False)
    manager = PlansManager(record)
    network = (torch.nn.Conv2d if configuration == '2d' else torch.nn.Conv3d)(1, 2, 1)
    with torch.no_grad():
        network.weight[:] = 0
        network.bias[:] = torch.tensor([0., 1.])
    weights = deepcopy(network.state_dict())
    second = deepcopy(weights); second['bias'] = torch.tensor([0., 2.])
    predictor = nnUNetPredictor(device=torch.device('cpu'), use_mirroring=False,
        perform_everything_on_device=False, allow_tqdm=False, verbose=False, verbose_preprocessing=False)
    metadata = dict(labels={'background': 0, 'target': 1}, channel_names={'0': 'CT'}, file_ending='.nii.gz')
    predictor.manual_initialization(network, manager, manager.get_configuration(configuration),
                                   [weights, second], metadata, 'nnUNetTrainer', (0, 1) if configuration == '2d' else (0, 1, 2))
    original = source()
    input_record = stage_input(original, tmp_path, threading.Event())
    request = {'source': input_record, 'model': {'component': {
        'adapter': {'configuration': configuration, 'folds': ['0', '1']},
        'outputs': [{'labels': [{'value': 0}, {'value': 1}]}], 'empty_prediction_policy': 'valid_empty'}}}
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(model_worker, 'verify_artifacts', lambda component: None)
    previous = torch.get_num_threads()
    torch.set_num_threads(1)
    try:
        evidence = model_worker.predict(request, predictor)
    finally:
        torch.set_num_threads(previous)
    values = np.load(tmp_path / 'labels.npy', allow_pickle=False)
    assert values.shape == original.snapshot.values.shape == (3, 4, 5)
    assert evidence['affine_lps'] == input_record['affine_lps']
    assert evidence['preprocessing_passes'] == 1 and evidence['shape'] == [3, 4, 5]
    assert evidence['transpose_forward'] == [1, 0, 2]
    assert np.any(values[0]) and np.any(values[-1])  # Whole case, including multiple slices.


def test_real_lowres_configuration_omits_unimplemented_cascade_export(capsys):
    record = plans()
    record['configurations']['3d_lowres']['next_stage'] = '3d_cascade_fullres'
    manager = PlansManager(record).get_configuration('3d_lowres')
    trainer_instance = SimpleNamespace(configuration_manager=manager, is_cascaded=False)
    module = SimpleNamespace(get_trainer_from_args=lambda *args: trainer_instance)
    module.run_training_entry = lambda: module.get_trainer_from_args()
    run(None, ['731', '3d_lowres', '0'], module=module)
    assert manager.next_stage_names is None
    assert record['configurations']['3d_lowres']['next_stage'] == '3d_cascade_fullres'
    assert 'cascade execution is deferred' in capsys.readouterr().out
