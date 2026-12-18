"""Read-only preparation is never promoted to model execution readiness."""
from copy import deepcopy
import hashlib
import json
import sys

import pytest

from piriview.ai.contracts import ModelPackage
from piriview.ai.execution.preflight import inspect_package, component_problems, metadata_problems
from piriview.ai.registry import IntegrityState, LocalModelRegistry
from test_ai_registry import package_payload


def fixture_payload():
    payload = package_payload(b"not executable model bytes")
    component = payload["components"][0]
    component["artifacts"][0]["path"] = "checkpoint_best.pth"
    component["adapter"].update(preprocessing_owner="adapter", test_time_augmentation=False)
    plans = {"image_reader_writer": "SimpleITKIO", "configurations": {
        "3d_fullres": {"preprocessor_name": "DefaultPreprocessor", "patch_size": [8, 8, 8],
                       "architecture": {"network_class_name": "dynamic_network_architectures.architectures.unet.PlainConvUNet",
                                        "arch_kwargs": {}, "_kw_requires_import": []},
                       "normalization_schemes": ["CTNormalization"],
                       "resampling_fn_data": "resample_data_or_seg_to_shape",
                       "resampling_fn_seg": "resample_data_or_seg_to_shape",
                       "resampling_fn_probabilities": "resample_data_or_seg_to_shape"}}}
    dataset = {"channel_names": {"0": "CT"}, "labels": {"background": 0, "target": 1}, "file_ending": ".nii.gz"}
    return payload, plans, dataset


def install_fixture(tmp_path):
    payload, plans, dataset = fixture_payload()
    source = tmp_path / "source"
    source.mkdir()
    artifacts = []
    for role, filename, data in (
        ("checkpoint", "checkpoint_best.pth", b"not executable model bytes"),
        ("plans", "plans.json", json.dumps(plans).encode()),
        ("dataset_metadata", "dataset.json", json.dumps(dataset).encode()),
    ):
        (source / filename).write_bytes(data)
        artifacts.append({"artifact_id": "segment." + role, "role": role, "path": filename,
                          "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    payload["components"][0]["artifacts"] = artifacts
    (source / "model.json").write_text(json.dumps(payload))
    registry = LocalModelRegistry(tmp_path / "app")
    entry = registry.install(source)
    return registry, entry, source


def test_preparation_is_read_only_and_never_model_qualification(tmp_path):
    registry, entry, source = install_fixture(tmp_path)
    before = {p.name: p.read_bytes() for p in source.iterdir()}
    modules = set(sys.modules)
    report = inspect_package(registry, entry.install_id)
    assert report.ready_for_qualification
    assert not report.inference_ready
    assert report.components[0].artifacts_verified == 3
    assert "Run model remains unavailable" in report.summary()
    assert registry.get_entry(entry.install_id) == entry
    assert before == {p.name: p.read_bytes() for p in source.iterdir()}
    assert not any(n.split(".")[0] in {"torch", "nnunetv2"} for n in set(sys.modules) - modules)


def test_changed_weights_fail_without_deserializing(tmp_path):
    registry, entry, _source = install_fixture(tmp_path)
    (entry.managed_path / "checkpoint_best.pth").write_bytes(b"changed")
    report = inspect_package(registry, entry.install_id)
    assert not report.ready_for_qualification and not report.inference_ready
    assert registry.get_entry(entry.install_id).integrity is IntegrityState.CHANGED
    assert any("Artifact" in p for p in report.components[0].problems)


def test_disabled_package_cannot_pass(tmp_path):
    registry, entry, _source = install_fixture(tmp_path)
    registry.set_enabled(entry.install_id, False)
    assert not inspect_package(registry, entry.install_id).ready_for_qualification


@pytest.mark.parametrize("setting,value", [
    ("folds", []), ("folds", ["0", "1"]), ("folds", ["all"]),
    ("checkpoint_name", "../checkpoint_best.pth"), ("checkpoint_name", "auto"),
    ("configuration", "3d_cascade_fullres"), ("preprocessing_owner", "viewer"),
    ("test_time_augmentation", "false"), ("command", "arbitrary.exe"),
])
def test_unsupported_dispatch_settings_are_blocked(setting, value):
    payload, _plans, _dataset = fixture_payload()
    payload["components"][0]["adapter"].setdefault("settings", {})[setting] = value
    # AdapterSpec merges flattened fields, so replace the actual canonical field.
    if setting != "command":
        payload["components"][0]["adapter"][setting] = value
    component = ModelPackage.from_dict(payload).components[0]
    assert component_problems(component)


@pytest.mark.parametrize("problem", ["cascade", "inherited", "missing", "reader", "preprocessor", "manager",
                                     "patch", "channels", "labels", "regions", "format"])
def test_metadata_mismatches_block_preparation(problem):
    payload, plans, dataset = fixture_payload()
    config = plans["configurations"]["3d_fullres"]
    if problem == "cascade":
        config["previous_stage"] = "3d_lowres"
    elif problem == "inherited":
        config["inherits_from"] = "custom"
    elif problem == "missing":
        plans["configurations"] = {}
    elif problem == "reader":
        plans["image_reader_writer"] = "NibabelIOWithReorient"
    elif problem == "preprocessor":
        config["preprocessor_name"] = "CustomPreprocessor"
    elif problem == "manager":
        plans["label_manager"] = "CustomLabels"
    elif problem == "patch":
        config["patch_size"] = [True, 8, 8]
    elif problem == "channels":
        dataset["channel_names"]["1"] = "PET"
    elif problem == "labels":
        dataset["labels"]["target"] = 2
    elif problem == "regions":
        dataset["labels"]["target"] = [1, 2]
    else:
        dataset["file_ending"] = ".png"
    assert metadata_problems(ModelPackage.from_dict(payload).components[0], plans, dataset)


def test_custom_architecture_is_not_approved_and_stock_metadata_is_not_trainer_evidence(tmp_path):
    registry, entry, _ = install_fixture(tmp_path)
    _, plans, dataset = fixture_payload()
    component = registry.load_record(entry.install_id).components[0]
    assert not component_problems(component)
    assert not metadata_problems(component, plans, dataset)
    altered = deepcopy(plans)
    altered["configurations"]["3d_fullres"]["architecture"] = {"network_class_name": "untrusted.module"}
    assert metadata_problems(component, altered, dataset)


@pytest.mark.parametrize("target", ["os.system", "torch.custom.exec", ["module"], None])
def test_architecture_import_allowlist(target):
    payload, plans, dataset = fixture_payload()
    architecture = plans["configurations"]["3d_fullres"]["architecture"]
    architecture.update(arch_kwargs={"conv_op": target}, _kw_requires_import=["conv_op"])
    assert metadata_problems(ModelPackage.from_dict(payload).components[0], plans, dataset)


@pytest.mark.parametrize("configuration", ["2d", "3d_lowres", "3d_fullres"])
def test_reported_stock_architecture_accepts_public_leaky_relu_alias(configuration):
    payload, plans, dataset = fixture_payload()
    config = plans["configurations"].pop("3d_fullres")
    plans["configurations"][configuration] = config
    dimensions = 2 if configuration == "2d" else 3
    payload["components"][0]["adapter"]["configuration"] = configuration
    component = ModelPackage.from_dict(payload).components[0]
    config["patch_size"] = [8] * dimensions
    config["architecture"]["arch_kwargs"] = {
        "conv_op": f"torch.nn.modules.conv.Conv{dimensions}d",
        "norm_op": f"torch.nn.modules.instancenorm.InstanceNorm{dimensions}d",
        "dropout_op": None, "nonlin": "torch.nn.LeakyReLU"}
    config["architecture"]["_kw_requires_import"] = ["conv_op", "norm_op", "dropout_op", "nonlin"]
    assert not metadata_problems(component, plans, dataset)
    config["architecture"]["arch_kwargs"]["nonlin"] = "torch.nn.CustomActivation"
    problems = metadata_problems(component, plans, dataset)
    assert any("nonlin='torch.nn.CustomActivation'" in p for p in problems)
