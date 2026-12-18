"""Nonexecuting AI-06 package preflight. Never imports an ML framework or weights.

Passing this check is NOT model qualification. Checkpoint-internal trainer/API,
runtime/device and reference prediction still need explicit owned execution.
"""
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
import hashlib
import re
import stat

from piriview.ai.contracts import ModelPackage, PortKind, strict_json_loads, record_digest
from piriview.ai.contracts.package import CapabilityStatus
from piriview.ai.registry import InstallationState, IntegrityState

MAX_METADATA_BYTES = 8 * 1024**2
SUPPORTED_CONFIGURATIONS = frozenset({"2d", "3d_lowres", "3d_fullres"})
SETTINGS = frozenset({"dataset_id", "configuration", "folds", "checkpoint_name", "checkpoint_names", "trainer",
                      "test_time_augmentation", "preprocessing_owner",
                      "representation_mode", "slice_metadata_schema"})


@dataclass(frozen=True)
class ComponentCheck:
    component_id: str
    configuration: str
    artifacts_verified: int
    problems: tuple[str, ...]


@dataclass(frozen=True)
class PackagePreflight:
    install_id: str
    package_sha256: str
    display_name: str
    components: tuple[ComponentCheck, ...]
    problems: tuple[str, ...]

    @property
    def ready_for_qualification(self):
        return bool(self.components) and not self.problems and not any(c.problems for c in self.components)

    @property
    def inference_ready(self):
        # No caller may promote static metadata inspection to execution readiness.
        return False

    def summary(self):
        lines = [self.display_name,
                 "Package: " + self.package_sha256,
                 "Preparation: " + ("Passed — ready for qualification" if self.ready_for_qualification
                                    else "Needs attention"),
                 "Model execution: not performed. Run model remains unavailable."]
        lines.extend("• " + p for p in self.problems)
        for component in self.components:
            lines.append(f"\n{component.component_id} — {component.configuration}; "
                         f"{component.artifacts_verified} declared artifacts verified")
            lines.extend("• " + p for p in component.problems)
        lines.extend(["", "Still required before prediction:",
                      "• Explicit trust of these exact checkpoint bytes (not just the Python interpreter).",
                      "• Owned model loading and exact runtime/device qualification.",
                      "• A reviewed reference prediction, spatial checks and result-adoption safeguards.",
                      "No software was installed, no files were copied, and no model was loaded."])
        return "\n".join(lines)


def inspect_package(registry, install_id):
    """Run on a background worker; rehash via the registry's public use boundary."""
    entry = registry.get_entry(install_id)
    package = registry.load_record(install_id)
    problems = []
    if not isinstance(package, ModelPackage):
        problems.append("Imported draft: model/runtime qualification remains pending. Metadata repair does not grant qualification.")
    if entry.state not in {InstallationState.INSTALLED, InstallationState.DRAFT}:
        problems.append("The managed installation is unavailable or requires recovery.")
    if entry.integrity is not IntegrityState.VERIFIED:
        problems.append("Use Verify in Model Manager to repair/review the installation integrity state first.")
    if not entry.enabled and isinstance(package, ModelPackage):
        problems.append("The package is disabled. Only a reviewed, enabled package may proceed to qualification.")
    checks = []
    for component in package.components:
        issues = list(component_problems(component))
        paths = {}
        verified = 0
        for artifact in component.artifacts:
            try:
                paths[artifact.role] = registry.resolve_artifact(install_id, artifact.artifact_id)
                verified += 1
            except (OSError, ValueError, RuntimeError) as error:
                issues.append(f"Artifact {artifact.artifact_id}: {error}")
        if "plans" in paths and "dataset_metadata" in paths:
            try:
                digests = {a.role: a.sha256 for a in component.artifacts}
                issues.extend(metadata_problems(component, _read_metadata(paths["plans"], digests["plans"]),
                                                _read_metadata(paths["dataset_metadata"], digests["dataset_metadata"])))
            except (OSError, ValueError) as error:
                issues.append(f"Model metadata: {error}")
        checks.append(ComponentCheck(component.component_id, str(component.adapter.settings.get("configuration", "unknown")),
                                     verified, tuple(issues)))
    # Detect concurrent removal/disable or manifest replacement; static results
    # are still evidence at a time, never a reusable execution authorization.
    current = registry.get_entry(install_id)
    if (current.package_sha256 != entry.package_sha256 or current.enabled != entry.enabled
            or current.state != entry.state
            or record_digest(registry.load_record(install_id)) != entry.package_sha256):
        problems.append("The installation changed during preparation. Repeat the check.")
    return PackagePreflight(install_id, entry.package_sha256, entry.display_name, tuple(checks), tuple(problems))


def _read_metadata(path, expected_sha256):
    path = Path(path)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ValueError("Metadata must remain a regular file, not a link")
    if info.st_size > MAX_METADATA_BYTES:
        raise ValueError("Metadata exceeds the 8 MiB preparation limit")
    with path.open("rb") as stream:
        data = stream.read(MAX_METADATA_BYTES + 1)
    if len(data) > MAX_METADATA_BYTES:
        raise ValueError("Metadata exceeds the 8 MiB preparation limit")
    if hashlib.sha256(data).hexdigest() != expected_sha256:
        raise ValueError("Metadata changed after artifact verification. Repeat the check.")
    result = strict_json_loads(data)
    if not isinstance(result, dict):
        raise ValueError("Expected a JSON metadata object")
    return result


def component_problems(component):
    adapter, issues = component.adapter, []
    if (adapter.adapter_id != "nnunet.v2" or adapter.api_version != 1
            or adapter.framework != "nnunetv2"):
        issues.append("No execution adapter is qualified for this framework/API; importing other models remains supported.")
    if component.task != "segmentation" or component.capabilities["infer"].status is not CapabilityStatus.SUPPORTED:
        issues.append("This adapter requires an explicitly declared segmentation/infer capability.")
    settings = adapter.settings
    if set(settings) - SETTINGS:
        issues.append("Unsupported adapter settings; commands, custom code and extra runtime options are not accepted.")
    from piriview.ai.runtime.model_worker import SUPPORTED_TRAINERS
    if settings.get("trainer", "nnUNetTrainer") not in SUPPORTED_TRAINERS:
        issues.append("Unsupported trainer for the fixed nnU-Net adapter.")
    selected_slices = settings.get("representation_mode") == "selected_slices"
    if "representation_mode" in settings and not selected_slices:
        issues.append("Unsupported selected-slice representation mode.")
    if "slice_metadata_schema" in settings and not selected_slices:
        issues.append("Slice metadata schema requires the selected-slice representation.")
    if selected_slices and (settings.get("configuration") != "2d" or
                            settings.get("slice_metadata_schema") != "piriview.slice_metadata.v1"):
        issues.append("Selected-slice model requires nnU-Net 2D and PiriView slice metadata v1.")
    configuration = settings.get("configuration")
    if not isinstance(configuration, str) or configuration not in SUPPORTED_CONFIGURATIONS:
        issues.append("Only 2d, 3d_lowres and 3d_fullres are in this adapter's preparation scope.")
    folds = settings.get("folds")
    valid_folds = (isinstance(folds, (tuple, list)) and 1 <= len(folds) <= 20
                   and all(isinstance(f, str) and re.fullmatch(r"[0-9]{1,2}", f) for f in folds)
                   and len(set(folds)) == len(folds))
    if not valid_folds:
        issues.append("Declare unique explicit numeric folds; auto-detection is unavailable.")
    roles = [a.role for a in component.artifacts]
    if (not valid_folds or roles.count("checkpoint") != len(folds) or roles.count("plans") != 1
            or roles.count("dataset_metadata") != 1 or set(roles) - {"checkpoint", "plans", "dataset_metadata"}):
        issues.append("Declare one checkpoint per selected fold, one plans and one dataset_metadata artifact.")
    checkpoint_folds = []
    checkpoint = settings.get("checkpoint_name")
    names = settings.get("checkpoint_names")
    if names is not None:
        if (checkpoint is not None or not valid_folds or not isinstance(names, Mapping)
                or set(names) != set(folds) or any(n not in ("checkpoint_final.pth", "checkpoint_best.pth",
                                                             "checkpoint_latest.pth") for n in names.values())):
            issues.append("Declare exactly one supported checkpoint name per selected fold.")
    elif (not isinstance(checkpoint, str)
            or re.fullmatch(r"checkpoint_[A-Za-z0-9_-]+\.pth", checkpoint) is None):
        issues.append("Declare an exact checkpoint filename, not a path or fallback.")
    for artifact in component.artifacts:
        if artifact.role == "checkpoint" and artifact.path is not None:
            path = PurePosixPath(artifact.path)
            expected = names.get(path.parent.name.removeprefix("fold_")) if isinstance(names, Mapping) else checkpoint
            if path.name != expected:
                issues.append("Checkpoint artifact filename differs from checkpoint_name; no fallback or substitution is allowed.")
            if path.parent.name.startswith("fold_") and isinstance(folds, (tuple, list)) and len(folds) == 1:
                if path.parent.name != "fold_" + str(folds[0]):
                    issues.append("Checkpoint artifact fold directory differs from the declared fold.")
            if valid_folds and len(folds) > 1:
                checkpoint_folds.append(path.parent.name.removeprefix("fold_") if path.parent.name.startswith("fold_") else None)
    if valid_folds and len(folds) > 1 and (set(checkpoint_folds) != set(folds) or len(checkpoint_folds) != len(folds)):
        issues.append("Each ensemble checkpoint must have a unique declared fold directory.")
    if settings.get("preprocessing_owner") != "adapter":
        issues.append("Declare preprocessing_owner as adapter; PiriView must not normalize the input a second time.")
    if type(settings.get("test_time_augmentation")) is not bool:
        issues.append("Declare test_time_augmentation explicitly as true or false.")
    # Network dimensionality belongs to the plan, not the logical case signature.
    dimensions = 2 if configuration == "2d" and component.inputs and component.inputs[0].spatial_dimensions == 2 else 3
    # Preserve legacy explicitly slice-scoped packages; TRAIN uses 3D ports even
    # for a 2D network and never creates these legacy slice contracts.
    if (len(component.inputs) != 1 or component.inputs[0].kind is not PortKind.IMAGE
            or len(component.inputs[0].channels) != 1 or component.inputs[0].spatial_dimensions != dimensions
            or not component.inputs[0].required):
        issues.append("This bounded adapter expects one required scalar image channel with matching dimensions.")
    if (len(component.outputs) != 1 or component.outputs[0].kind is not PortKind.LABELMAP
            or component.outputs[0].spatial_dimensions != dimensions or not component.outputs[0].required):
        issues.append("This bounded adapter expects one required labelmap with matching dimensions.")
    elif (component.outputs[0].geometry != "same_as:" + component.inputs[0].name
          or component.outputs[0].coverage != ("single_slice" if selected_slices else "whole_input")):
        issues.append("The labelmap must explicitly retain the input grid and whole-input coverage.")
    if component.empty_prediction_policy not in {"failure", "valid_empty"}:
        issues.append("Declare a supported empty_prediction_policy (failure or valid_empty).")
    return tuple(issues)


def metadata_problems(component, plans, dataset):
    """Inspect declarations only; deliberately do not deserialize checkpoints."""
    issues = []
    config_name = component.adapter.settings.get("configuration")
    configurations = plans.get("configurations")
    config = configurations.get(config_name) if isinstance(configurations, dict) and isinstance(config_name, str) else None
    if not isinstance(config, dict):
        return ("The declared configuration is missing from plans.json.",)
    if config.get("inherits_from") is not None or config.get("previous_stage") is not None:
        issues.append("Inherited/cascade plans need a separately tested adapter; they are not silently flattened.")
    if plans.get("image_reader_writer") != "SimpleITKIO":
        issues.append("Only SimpleITKIO native-axis transport is currently in preparation scope.")
    if config.get("preprocessor_name") != "DefaultPreprocessor":
        issues.append("Only the framework's DefaultPreprocessor is in preparation scope.")
    if plans.get("label_manager", "LabelManager") != "LabelManager":
        issues.append("Custom label managers are outside this adapter's scope.")
    architecture = config.get("architecture")
    if (not isinstance(architecture, dict) or not isinstance(architecture.get("network_class_name"), str)
            or architecture.get("network_class_name") not in {
        "dynamic_network_architectures.architectures.unet.PlainConvUNet",
        "dynamic_network_architectures.architectures.unet.ResidualEncoderUNet",
    }):
        issues.append("An explicit supported stock nnU-Net architecture is required; custom network classes are not approved.")
    else:
        kwargs = architecture.get("arch_kwargs")
        imports = architecture.get("_kw_requires_import")
        safe_imports = {
            "conv_op": {"torch.nn.modules.conv.Conv2d", "torch.nn.modules.conv.Conv3d"},
            "norm_op": {"torch.nn.modules.instancenorm.InstanceNorm2d", "torch.nn.modules.instancenorm.InstanceNorm3d"},
            "dropout_op": {None},
            "nonlin": {"torch.nn.modules.activation.LeakyReLU", "torch.nn.LeakyReLU"},
        }
        if (not isinstance(kwargs, dict) or not isinstance(imports, list)
                or len(imports) != len(set(str(v) for v in imports))
                or any(not isinstance(k, str) or k not in safe_imports for k in imports)):
            issues.append("Unsupported architecture import declarations.")
        else:
            for key in imports:
                target = kwargs.get(key)
                if not isinstance(target, (str, type(None))) or target not in safe_imports[key]:
                    issues.append(f"Unsupported architecture import {key}={str(target)[:160]!r}; "
                                  "the fixed stock allowlist is required.")
    normalizers = config.get("normalization_schemes")
    if (not isinstance(normalizers, list) or len(normalizers) != 1 or not isinstance(normalizers[0], str)
            or normalizers[0] not in {"CTNormalization", "ZScoreNormalization", "NoNormalization",
                                      "RescaleTo01Normalization", "RGBTo01Normalization"}):
        issues.append("Unsupported or missing normalization scheme.")
    for key in ("resampling_fn_data", "resampling_fn_seg", "resampling_fn_probabilities"):
        if not isinstance(config.get(key), str) or config.get(key) not in {"resample_data_or_seg_to_shape", "resample_torch_fornnunet"}:
            issues.append(f"Unsupported or missing {key} function.")
    dimensions = 2 if config_name == "2d" else 3
    patch = config.get("patch_size")
    if (not isinstance(patch, list) or len(patch) != dimensions
            or any(type(v) is not int or not 1 <= v <= 1024 for v in patch)):
        issues.append("Invalid or unsupported inference patch dimensions.")
    names = dataset.get("channel_names")
    if (not isinstance(names, dict) or set(names) != {"0"}
            or not isinstance(names.get("0"), str)):
        issues.append("Dataset must declare exactly one scalar channel.")
    elif len(component.inputs) == 1 and len(component.inputs[0].channels) == 1:
        if names["0"] != component.inputs[0].channels[0].name:
            issues.append("Dataset channel name differs from the package channel declaration; review it explicitly.")
    labels = dataset.get("labels")
    declared = component.outputs[0].labels if len(component.outputs) == 1 else ()
    expected = {label.name: label.value for label in declared}
    if (component.adapter.settings.get("representation_mode") == "selected_slices"
            and isinstance(labels, dict) and "ignore" in labels):
        expected["ignore"] = len(expected)
    if (not isinstance(labels, dict) or any(type(v) is not int for v in labels.values())
            or labels != expected or labels.get("background") != 0):
        issues.append("Dataset label names/values must match the package exactly; region-based labels are unsupported.")
    if not isinstance(dataset.get("file_ending"), str) or dataset.get("file_ending") not in {".nii.gz", ".nii"}:
        issues.append("This adapter's reference transport requires an explicit NIfTI file ending.")
    return tuple(issues)
