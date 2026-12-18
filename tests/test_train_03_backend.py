"""Actual nnU-Net 2.8.1 transform API and torch CPU/spawn AUG-07 gate.

Uses real installed classes/formatters without training a network or patient data.
"""

import hashlib
import importlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

# A dedicated scoped CI step installs these exact provider dependencies.
torch = pytest.importorskip("torch")
pytest.importorskip("nnunetv2")
from nnunetv2.training.nnUNetTrainer.nnUNetTrainer import nnUNetTrainer
from piriview.ai.training.augmentation import (
    AugmentationConfiguration as Config,
    Operation,
)
from piriview.ai.training.array_augmentation import RecipeTransform
from piriview.ai.training.nnunet_augmentation import configure_trainer, snapshot


def trainer(fold=0):
    result = nnUNetTrainer.__new__(nnUNetTrainer)
    result.fold = fold
    result.is_ddp = False
    result.is_cascaded = False
    result.inference_allowed_mirroring_axes = (0, 1, 2)
    return result


def transform_kwargs():
    return dict(
        patch_size=(8, 8, 8),
        rotation_for_DA=(-0.5, 0.5),
        deep_supervision_scales=None,
        mirror_axes=(0, 1, 2),
        do_dummy_2d_data_aug=False,
        use_mask_for_norm=[False],
        is_cascaded=False,
        foreground_labels=[1],
        regions=None,
        ignore_label=255,
    )


def arrays():
    image = torch.arange(10**3, dtype=torch.float32).reshape(1, 10, 10, 10) / 1000
    labels = torch.zeros((1, 10, 10, 10), dtype=torch.int16)
    labels[:, 3:5, 3:5, 3:5] = 1
    labels[:, 6:8, 6:8, 6:8] = 255
    labels[:, 0] = -1
    return image, labels


@pytest.mark.parametrize("mode", ["none", "custom", "engine_default"])
def test_actual_modes_replace_default_without_double_augmentation(
    mode, tmp_path, capsys
):
    configuration = Config(
        mode=mode,
        recipe_id="test.recipe",
        seed_mode="explicit",
        seed=12345,
        operations=(Operation("brightness", 1, {"multiplier": [2, 2]}),),
    )
    instance = trainer()
    installed = Path(importlib.import_module(nnUNetTrainer.__module__).__file__)
    initial = hashlib.sha256(installed.read_bytes()).hexdigest()
    effective = tmp_path / "runtime.json"
    effective.write_text(json.dumps({"augmentation": snapshot(configuration, 0)}))
    native_calls = []
    native = instance.get_training_transforms
    # A spy retains the precise stock signature used by the API check.
    import functools

    @functools.wraps(native)
    def tracked(*args, **kwargs):
        native_calls.append(1)
        return native(*args, **kwargs)

    instance.get_training_transforms = tracked
    configure_trainer(instance, snapshot(configuration, 0), effective)
    transforms = instance.get_training_transforms(**transform_kwargs())
    text = capsys.readouterr().out
    if mode == "engine_default":
        assert native_calls == [1]
        assert "Effective native augmentation" in text
        assert "GaussianNoiseTransform" in repr(transforms.transform)
    else:
        assert not native_calls
        assert "PiriView recipe only" in text
        assert "GaussianNoiseTransform" not in repr(transforms.transform)
        image, labels = arrays()
        result = transforms(image=image, segmentation=labels)
        expected = image[:, 1:9, 1:9, 1:9] * (2 if mode == "custom" else 1)
        assert torch.equal(result["image"], expected)
        assert torch.equal(result["segmentation"], labels[:, 1:9, 1:9, 1:9])
        assert instance.inference_allowed_mirroring_axes is None
        if mode == "none":
            assert "No stochastic training-time augmentation" in text
    assert hashlib.sha256(installed.read_bytes()).hexdigest() == initial
    recorded = json.loads(effective.read_text())["augmentation"]
    assert recorded["configuration"] == configuration.to_dict()
    assert recorded["backend_versions"]["nnunetv2"] == "2.8.1"
    assert recorded["effective_transforms"]


def test_real_formatting_deep_supervision_regions_and_ignore_label():
    configuration = Config(
        mode="custom", operations=(Operation("rotation", 1, {"degrees": [20, 20]}),)
    )
    instance = trainer()
    configure_trainer(instance, snapshot(configuration, 0))
    kwargs = transform_kwargs()
    kwargs.update(
        deep_supervision_scales=((1, 1, 1), (0.5, 0.5, 0.5)),
        regions=[(1,)],
        ignore_label=255,
    )
    result = instance.get_training_transforms(**kwargs)(
        **dict(zip(("image", "segmentation"), arrays()))
    )
    assert len(result["segmentation"]) == 2
    assert result["segmentation"][0].shape == (2, 8, 8, 8)
    assert set(torch.unique(result["segmentation"][0]).tolist()) <= {0, 1}
    assert (
        result["segmentation"][0][1].sum() > 0
    )  # ignore region channel remains present


def test_backend_seed_inputs_per_worker_distinct_and_factory_restored(monkeypatch):
    module = importlib.import_module(nnUNetTrainer.__module__)
    captured = []
    original = lambda *args, **kwargs: (
        captured.append(kwargs["seeds"]) or kwargs["seeds"]
    )
    monkeypatch.setattr(module, "NonDetMultiThreadedAugmenter", original)
    configuration = Config(recipe_id="seed.test", seed_mode="explicit", seed=0)

    def execute():
        instance = trainer()
        instance.get_dataloaders = lambda: (
            module.NonDetMultiThreadedAugmenter(num_processes=2),
            module.NonDetMultiThreadedAugmenter(num_processes=2),
        )
        configure_trainer(instance, snapshot(configuration, 0))
        result = instance.get_dataloaders()
        assert module.NonDetMultiThreadedAugmenter is original
        return result

    first = execute()
    second = execute()
    assert first == second and first[0] != first[1] and first[0][0] != first[0][1]
    instance = trainer()
    instance.get_dataloaders = lambda: (_ for _ in ()).throw(
        RuntimeError("loader error")
    )
    configure_trainer(instance, snapshot(configuration, 0))
    with pytest.raises(RuntimeError):
        instance.get_dataloaders()
    assert module.NonDetMultiThreadedAugmenter is original


@pytest.mark.parametrize("field,value", [("fingerprint", "bad"), ("fold_seed", 9)])
def test_tampered_snapshot_refused_before_loader(field, value):
    configuration = Config()
    payload = {**snapshot(configuration, 0), field: value}
    with pytest.raises(ValueError, match="mismatch"):
        configure_trainer(trainer(), payload)


def test_recipe_transform_windows_spawn_isolated_path(tmp_path):
    script = tmp_path / "spawn_smoke.py"
    source_root = Path(__file__).resolve().parents[1] / "src"
    # Dependency paths are supplied only for this scratch test interpreter. -I
    # ignores PYTHONPATH exactly as the production owned entrypoint does.
    import nnunetv2

    dependency_paths = [
        str(Path(torch.__file__).resolve().parent.parent),
        str(Path(nnunetv2.__file__).resolve().parent.parent),
    ]
    script.write_text(
        f"""
import sys
sys.path[:0]={repr([str(source_root), *dependency_paths])}
import multiprocessing as mp
import torch
from piriview.ai.training.array_augmentation import RecipeTransform
from piriview.ai.training.augmentation import AugmentationConfiguration

def worker(transform,queue):
 x=torch.ones((1,6,6,6)); y=torch.zeros((1,6,6,6),dtype=torch.int16)
 out=transform(image=x,segmentation=y)
 queue.put((float(out['image'].sum()),tuple(out['segmentation'].shape)))

if __name__=='__main__':
 transform=RecipeTransform(AugmentationConfiguration(mode='none'),(4,4,4))
 context=mp.get_context('spawn'); q=context.Queue(); p=context.Process(target=worker,args=(transform,q))
 p.start(); result=q.get(timeout=30); p.join(timeout=30)
 assert p.exitcode==0 and result==(64.,(1,4,4,4)),result
 print('spawn transforms passed')
""",
        encoding="utf-8",
    )
    result = subprocess.run(
        [sys.executable, "-I", str(script)], capture_output=True, text=True, timeout=60
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_unsupported_auxiliary_targets_not_silently_ignored():
    image, seg = arrays()
    with pytest.raises(ValueError, match="does not support"):
        RecipeTransform(Config(mode="none"), (8, 8, 8))(
            image=image, segmentation=seg, regression_target=torch.ones(1)
        )
