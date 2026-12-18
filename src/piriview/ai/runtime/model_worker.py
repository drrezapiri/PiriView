"""Fixed trusted-model qualification and prediction worker.

Checkpoint deserialization can execute code. The application requires explicit
trust of the exact staged bytes before launching this owned (not sandboxed) worker.
"""
import hashlib
import importlib.metadata
import json
import math
import os
from pathlib import Path
import platform
import sys

PACKAGES = ("torch", "nnunetv2", "dynamic-network-architectures", "numpy", "scipy", "SimpleITK")


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def validate_deployment(model):
    """This nnU-Net adapter interprets its own method; legacy packages stay valid."""
    deployment = model.get("deployment")
    if deployment is None:
        return
    folds = model["component"]["adapter"]["folds"]
    if "folds" in deployment and [str(i) for i in deployment["folds"]] != list(folds):
        raise ValueError("Registry deployment folds differ from the nnU-Net adapter.")
    method = deployment.get("method")
    if method is not None:
        expected = "nnunet.v2.multifold" if len(folds) > 1 else "nnunet.v2.single_fold"
        if method.get("id") != expected or method.get("output_policy") != "final_per_declared_output":
            raise ValueError("Unsupported nnU-Net deployment method or final-output policy.")
        if deployment.get("engine_id") != "local_nnunet":
            raise ValueError("nnU-Net deployment requires the Local nnU-Net engine.")
        combination = "mean_prediction_logits" if len(folds) > 1 else "single_prediction"
        if method.get("metadata", {}).get("combination") != combination:
            raise ValueError("nnU-Net deployment combination metadata differs from its method.")


def file_hash(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        while block := stream.read(1024**2):
            digest.update(block)
    return digest.hexdigest()


def inventory(*, files=False):
    entries = sorted((str(d.metadata.get("Name", "")), d.version) for d in importlib.metadata.distributions())
    if len(entries) > 4096:
        raise ValueError("Dependency inventory exceeds limit.")
    digest = hashlib.sha256(canonical(entries).encode())
    if files:
        # Detect in-place installs/edits, not just version-label changes. This is
        # an unchanged-files lease in an explicitly trusted local environment,
        # not protection against a hostile administrator forging file metadata.
        count = 0
        for distribution in sorted(importlib.metadata.distributions(), key=lambda d: str(d._path)):
            for item in sorted(distribution.files or (), key=str):
                if str(item).endswith(('.pyc', '.pyo')):
                    continue
                count += 1
                if count > 500000:
                    raise ValueError('Runtime file inventory exceeds batch limit.')
                path = distribution.locate_file(item)
                try:
                    info = path.stat()
                except FileNotFoundError:
                    # Installed metadata can retain absent auxiliary launchers.
                    # Record absence so a repair/removal still invalidates reuse;
                    # required AI imports and qualification remain mandatory.
                    digest.update(canonical((str(path.resolve()), 'missing')).encode())
                    continue
                digest.update(canonical((str(path.resolve()), info.st_size, info.st_mtime_ns,
                                         info.st_ctime_ns, info.st_ino, info.st_mode)).encode())
    return digest.hexdigest()


def staged_artifact_name(component, artifact):
    """Fixed transport names retain legacy one-fold staging without collisions."""
    if artifact["role"] == "checkpoint" and len(component["adapter"]["folds"]) > 1:
        fold = Path(artifact["path"]).parent.name
        if fold not in {"fold_" + f for f in component["adapter"]["folds"]}:
            raise ValueError("Checkpoint transport has no declared fold")
        return "checkpoint_" + fold
    return artifact["role"]


def verify_artifacts(component):
    for artifact in component["artifacts"]:
        path = Path(staged_artifact_name(component, artifact))
        if path.is_symlink() or path.stat().st_size != artifact["size_bytes"] or file_hash(path) != artifact["sha256"]:
            raise ValueError("Staged model artifact changed; qualification rejected.")


# Verified against nnunetv2 2.8.1's training_length/nnUNetTrainer_Xepochs.py.
# manual_initialization takes a name for provenance. Never look it up as a class.
SUPPORTED_TRAINERS = ("nnUNetTrainer", "nnUNetTrainer_100epochs")


def check_checkpoint(checkpoint, component, plans, dataset, fold=None):
    settings = component["adapter"]
    trainer = settings.get("trainer", "nnUNetTrainer")
    if trainer not in SUPPORTED_TRAINERS or not isinstance(checkpoint, dict) or checkpoint.get("trainer_name") != trainer:
        raise ValueError("Checkpoint trainer differs from the reviewed supported trainer. Select matching original files.")
    args = checkpoint.get("init_args")
    if not isinstance(args, dict) or args.get("configuration") != settings["configuration"]:
        raise ValueError("Checkpoint configuration differs from the reviewed component.")
    if str(args.get("fold")) != (settings["folds"][0] if fold is None else fold):
        raise ValueError("Checkpoint fold differs from the reviewed component.")
    if args.get("plans") != plans or args.get("dataset_json") != dataset:
        raise ValueError("Checkpoint training plans/dataset differ from the reviewed artifacts.")
    axes = checkpoint.get("inference_allowed_mirroring_axes")
    dimensions = 2 if settings["configuration"] == "2d" else 3
    if axes is not None and (not isinstance(axes, (list, tuple)) or
            any(type(a) is not int or not 0 <= a < dimensions for a in axes) or len(set(axes)) != len(axes)):
        raise ValueError("Checkpoint mirroring axes are invalid.")
    if settings["test_time_augmentation"] and not axes:
        raise ValueError("TTA was requested but the checkpoint declares no mirroring axes.")
    weights = checkpoint.get("network_weights")
    if not isinstance(weights, dict) or not weights:
        raise ValueError("Checkpoint has no network weights.")
    return weights, axes


def build_network(torch, config, heads):
    # No manifest-controlled import or recursive trainer lookup.
    from dynamic_network_architectures.architectures.unet import PlainConvUNet, ResidualEncoderUNet
    classes = {
        "dynamic_network_architectures.architectures.unet.PlainConvUNet": PlainConvUNet,
        "dynamic_network_architectures.architectures.unet.ResidualEncoderUNet": ResidualEncoderUNet,
    }
    architecture = config["architecture"]
    network_class = classes[architecture["network_class_name"]]
    kwargs = dict(architecture["arch_kwargs"])
    allowed = {"n_stages", "features_per_stage", "conv_op", "kernel_sizes", "strides",
               "n_conv_per_stage", "n_blocks_per_stage", "n_conv_per_stage_decoder", "conv_bias",
               "norm_op", "norm_op_kwargs", "dropout_op", "dropout_op_kwargs", "nonlin",
               "nonlin_kwargs", "nonlin_first", "stem_channels"}
    if set(kwargs) - allowed:
        raise ValueError("Unsupported stock architecture arguments.")
    imports = {
        "conv_op": {"torch.nn.modules.conv.Conv2d": torch.nn.Conv2d, "torch.nn.modules.conv.Conv3d": torch.nn.Conv3d},
        "norm_op": {"torch.nn.modules.instancenorm.InstanceNorm2d": torch.nn.InstanceNorm2d,
                    "torch.nn.modules.instancenorm.InstanceNorm3d": torch.nn.InstanceNorm3d},
        "dropout_op": {None: None},
        "nonlin": {"torch.nn.LeakyReLU": torch.nn.LeakyReLU, "torch.nn.modules.activation.LeakyReLU": torch.nn.LeakyReLU},
    }
    if set(architecture["_kw_requires_import"]) != set(imports):
        raise ValueError("The stock architecture must explicitly declare its four typed imports.")
    for key, mapping in imports.items():
        kwargs[key] = mapping[kwargs[key]]
    return network_class(input_channels=1, num_classes=heads, deep_supervision=False, **kwargs)


def smoke(component, device_name, *, return_predictor=False, prior=None):
    import torch
    from nnunetv2.inference.predict_from_raw_data import nnUNetPredictor
    from nnunetv2.utilities.plans_handling.plans_handler import PlansManager
    plans = json.loads(Path("plans").read_text(encoding="utf-8"))
    dataset = json.loads(Path("dataset_metadata").read_text(encoding="utf-8"))
    config_name = component["adapter"]["configuration"]
    config = plans["configurations"][config_name]
    patch = config["patch_size"]
    heads = len(dataset["labels"]) - int("ignore" in dataset["labels"])
    if math.prod(patch) > 16 * 1024**2 or not 2 <= heads <= 256:
        raise ValueError("Declared patch or output channels exceed the bounded model-test limit.")
    torch.set_num_threads(1)
    device = torch.device(device_name)
    hardware = {"type": device.type, "name": platform.processor() or platform.machine() or "unknown",
                "logical_cpus": os.cpu_count(), "index": None, "uuid": None,
                "total_memory": None, "capability": None, "cuda_runtime": torch.version.cuda,
                "cudnn": torch.backends.cudnn.version()}
    if device.type == "cuda":
        if not torch.cuda.is_available() or device.index >= torch.cuda.device_count():
            raise ValueError("Selected CUDA device is unavailable. Choose CPU or an installed CUDA-capable engine.")
        torch.cuda.set_device(device)
        props = torch.cuda.get_device_properties(device)
        hardware.update(name=props.name, index=device.index, uuid=str(getattr(props, "uuid", "unknown")),
                        total_memory=props.total_memory, capability=list(torch.cuda.get_device_capability(device)))
        torch.cuda.reset_peak_memory_stats(device)
    verify_artifacts(component)
    # Explicitly trusted bytes only. Never retry with a different checkpoint/fold.
    network = build_network(torch, config, heads)
    network.to(device).eval()
    parameters, axes = [], None
    expected = [1, heads, *patch]
    reuse_forward = prior is not None and prior['hardware'] == hardware
    for fold in component["adapter"]["folds"]:
        name = "checkpoint" if len(component["adapter"]["folds"]) == 1 else "checkpoint_fold_" + fold
        try:
            checkpoint = torch.load(name, map_location="cpu", weights_only=False)
        except Exception as error:
            raise ValueError(f"Cannot load the selected checkpoint for fold {fold}: {error}") from error
        weights, fold_axes = check_checkpoint(checkpoint, component, plans, dataset, fold)
        if parameters and fold_axes != axes:
            raise ValueError("Selected checkpoints disagree on mirroring axes")
        axes = fold_axes
        network.load_state_dict(weights, strict=True)
        # Qualify each selected fold, including finite output; do not let a valid
        # first fold hide invalid weights in a later member of an ensemble.
        if not reuse_forward:
            with torch.inference_mode():
                output = network(torch.zeros((1, 1, *patch), dtype=torch.float32, device=device))
                if (not isinstance(output, torch.Tensor) or list(output.shape) != expected
                        or not torch.isfinite(output).all().item() or output.device != device):
                    raise ValueError("Selected fold returned invalid or nonfinite synthetic logits on the selected device")
        parameters.append(weights)
        del checkpoint
    manager = PlansManager(plans)
    configuration = manager.get_configuration(config_name)
    predictor = nnUNetPredictor(device=device, use_mirroring=component["adapter"]["test_time_augmentation"],
                               perform_everything_on_device=device.type == "cuda", allow_tqdm=False)
    predictor.manual_initialization(network, manager, configuration, parameters, dataset, component["adapter"].get("trainer", "nnUNetTrainer"), axes)
    if reuse_forward:
        # Loading/strict state validation is still required for each fresh owned
        # process. Only the synthetic forward is reused on this stock adapter.
        verify_artifacts(component)
        return (prior, predictor) if return_predictor else prior
    if device.type == "cuda":
        torch.cuda.synchronize(device)
    verify_artifacts(component)
    evidence = {"hardware": hardware, "output_shape": expected, "dtype": "float32", "finite": True,
                "trainer": component["adapter"].get("trainer", "nnUNetTrainer"), "peak_cuda_bytes": torch.cuda.max_memory_allocated(device) if device.type == "cuda" else None}
    return (evidence, predictor) if return_predictor else evidence


# This file also runs standalone under the isolated engine interpreter (-I).
# The app imports these pure limits for input and result validation.
SCALAR_BYTES = 1024**3
LOGIT_BYTES = 2 * 1024**3
WORKER_BYTES = 16 * 1024**3
MIB = 1024**2


def check_volume_bytes(voxels, stored_bytes):
    if max(stored_bytes, voxels * 4) > SCALAR_BYTES:
        raise ValueError(f"Original volume exceeds the bounded scalar input: {stored_bytes / MIB:.1f} MiB "
                         f"stored, {voxels * 4 / MIB:.1f} MiB at float32, limit 1024 MiB.")


def check_score_bytes(native, projected, heads):
    if projected * 4 > SCALAR_BYTES:
        raise ValueError(f"Plan requires {projected * 4 / MIB:.1f} MiB at float32 "
                         "for preprocessing, above the 1024 MiB scalar limit.")
    scores = max(native, projected) * heads * 4
    if scores > LOGIT_BYTES:
        raise ValueError(f"Native restoration or padded prediction for {heads} labels requires "
                         f"{scores / MIB:.1f} MiB of class scores, above the 2048 MiB limit.")


def available_host_bytes():
    # The engine can be a separate Python installation. Query the host without
    # importing application packages or requiring an additional engine dependency.
    if os.name == "nt":
        import ctypes

        class MemoryStatus(ctypes.Structure):
            _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [
                (key, ctypes.c_uint64) for key in ("total", "available", "commit_total", "commit_free",
                                                   "virtual_total", "virtual_free", "extended")]

        status = MemoryStatus()
        status.length = ctypes.sizeof(status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return min(status.available, status.commit_free)
    try:
        fields = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
        available = int(fields["MemAvailable"].split()[0]) * 1024
        group = Path("/sys/fs/cgroup")
        for limit, usage in (("memory.max", "memory.current"),
                             ("memory/memory.limit_in_bytes", "memory/memory.usage_in_bytes")):
            if (group / limit).is_file():
                cap = (group / limit).read_text().strip()
                if cap != "max":
                    available = min(available, int(cap) - int((group / usage).read_text()))
        return max(0, available)
    except (OSError, ValueError, KeyError):
        return 256 * MIB


def check_prediction_memory(native, stored_bytes, projected, heads, available):
    check_score_bytes(native, projected, heads)
    # Concurrent arrays in the stock pipeline. Include native masks, input
    # copies, score accumulation and inverse resampling/argmax temporaries.
    preprocessing = 16 * native + 8 * projected
    inference = (8 + 6 * heads) * projected
    restoration = (4 + 2 * heads) * projected + (10 + 4 * heads) * native
    required = stored_bytes + max(preprocessing, inference, restoration)
    budget = min(WORKER_BYTES, available) * 3 // 4
    if required > budget:
        raise ValueError(f"Prediction estimates {required / MIB:.0f} MiB additional host memory for "
                         f"{native:,} native and {projected:,} projected voxels and {heads} labels. "
                         f"The current safe budget is {budget / MIB:.0f} MiB with 25% headroom. "
                         "CPU and CUDA both accumulate and restore labels in host memory.")


def predict(request, predictor):
    """One stock preprocessing pass, fixed device computation, native-grid inverse.

    v2.8.1 SimpleITKIO uses channel/zyx arrays and spacing in zyx order.
    CPU accumulation is selected up front even for CUDA; no OOM retry/device fallback.
    """
    import numpy as np
    import torch
    from nnunetv2.preprocessing.preprocessors.default_preprocessor import DefaultPreprocessor
    from nnunetv2.inference.export_prediction import convert_predicted_logits_to_segmentation_with_correct_shape
    source = request["source"]
    path = Path("input.npy")
    if path.is_symlink() or path.stat().st_size != source["size_bytes"] or file_hash(path) != source["sha256"]:
        raise ValueError("Original input transport changed.")
    data = np.load(path, allow_pickle=False, mmap_mode="r")
    shape = source["shape"]
    if (list(data.shape) != shape or data.dtype.str != source["dtype"] or data.ndim != 3
            or data.dtype.kind not in 'iuf' or any(n < 1 or n > 16384 for n in shape)):
        raise ValueError("Invalid bounded original input.")
    check_volume_bytes(data.size, data.nbytes)
    manager, config = predictor.plans_manager, predictor.configuration_manager
    permutation = list(manager.transpose_forward)
    inverse = list(manager.transpose_backward)
    if sorted(permutation) != [0, 1, 2] or [permutation[i] for i in inverse] != [0, 1, 2]:
        raise ValueError("Invalid plan axis inverse.")
    declared_inputs = request["model"]["component"].get("inputs", ())
    if declared_inputs and declared_inputs[0]["spatial_dimensions"] == 2 and (shape[0] != 1 or permutation[0] != 0):
        raise ValueError("Legacy 2D slice contracts require one axial slice and a preserved slice axis.")
    spacing = np.asarray(source["spacing_zyx"], dtype=float)
    target = list(config.spacing)
    if len(target) == 2:
        target = [spacing[permutation[0]], *target]
    if len(target) != 3 or not np.isfinite(target).all() or min(target) < 1e-6:
        raise ValueError("Invalid target spacing.")
    # Bound expansion before the framework allocates resampled arrays/logits.
    projected = np.maximum(1, np.round(np.asarray(shape)[permutation] * spacing[permutation] / target))
    heads = len(request["model"]["component"]["outputs"][0]["labels"])
    # Sliding windows pad short axes to at least the plan patch. For 2D the
    # leading axis is the slice count and is never padded to an in-plane patch.
    patch = config.patch_size
    padded = [1] * (3 - len(patch)) + list(patch)
    projected_voxels = math.prod(max(int(n), int(p)) for n, p in zip(projected, padded))
    check_prediction_memory(data.size, data.nbytes, projected_voxels, heads, available_host_bytes())
    if not np.isfinite(data).all():
        raise ValueError("Original input contains nonfinite values.")
    properties = {"spacing": spacing.tolist()}
    processed, segmentation_mask, properties = DefaultPreprocessor(verbose=False).run_case_npy(
        data[None], None, properties, manager, config, predictor.dataset_json)
    del segmentation_mask
    check_score_bytes(data.size, math.prod(processed.shape[1:]), heads)
    if not np.isfinite(processed).all():
        raise ValueError("Preprocessing produced nonfinite values.")
    predictor.perform_everything_on_device = False
    with torch.inference_mode():
        # nnU-Net 2.8.1 averages logits across list_of_parameters. Weights remain
        # separate; preprocessing and native-grid restoration each happen once.
        if len(request["model"]["component"]["adapter"]["folds"]) > 1:
            logits = predictor.predict_logits_from_preprocessed_data(torch.from_numpy(processed)).cpu()
        else:
            logits = predictor.predict_sliding_window_return_logits(torch.from_numpy(processed)).cpu()
        if not all(torch.isfinite(plane).all().item() for channel in logits for plane in channel):
            raise ValueError("Prediction produced nonfinite logits.")
        labels = convert_predicted_logits_to_segmentation_with_correct_shape(
            logits, manager, config, predictor.label_manager, properties,
            return_probabilities=False, num_threads_torch=1)
    del logits
    allowed = [v["value"] for v in request["model"]["component"]["outputs"][0]["labels"]]
    if (list(labels.shape) != shape or not all(np.isin(plane, allowed).all() for plane in labels)):
        raise ValueError("Prediction labels or native shape differ from the reviewed contract.")
    if request["model"]["component"]["empty_prediction_policy"] == "failure" and not np.any(labels):
        raise ValueError("Prediction is empty; the package declares this a failure.")
    np.save("labels.npy", labels.astype(np.uint16), allow_pickle=False)
    verify_artifacts(request["model"]["component"])
    if file_hash(path) != source["sha256"]:
        raise ValueError("Input changed during prediction.")
    return {"source_sha256": source["sha256"], "sha256": file_hash("labels.npy"),
            "size_bytes": Path("labels.npy").stat().st_size, "shape": shape,
            "affine_lps": source["affine_lps"], "dtype": "uint16",
            "preprocessing_passes": 1, "accumulation_device": "cpu",
            "transpose_forward": permutation, "transpose_backward": inverse,
            "shape_before_cropping": list(properties["shape_before_cropping"]),
            "crop_bbox": [[int(v) for v in pair] for pair in properties["bbox_used_for_cropping"]],
            "shape_after_cropping": list(properties["shape_after_cropping_and_before_resampling"]),
            "preprocessed_shape": list(processed.shape[1:])}


def main():
    if Path("request.json").stat().st_size > 256 * 1024:
        raise ValueError("Model-test request exceeds limit.")
    request = json.loads(Path("request.json").read_text(encoding="utf-8"))
    predicting = request.get("operation") == "model.predict"
    batch = predicting and request.get('protocol') == 4
    keys = {"protocol", "operation", "job_id", "model", "review_sha256", "device"}
    if predicting:
        keys.add("source")
    if batch:
        keys.add('setup')
    if set(request) != keys or request["protocol"] != (4 if batch else 3 if predicting else 2) or request["operation"] not in {"model.qualify", "model.predict"}:
        raise ValueError("Invalid model-test request.")
    if request["device"] not in {"cpu", *(f"cuda:{i}" for i in range(16))}:
        raise ValueError("Unsupported device.")
    if hashlib.sha256(canonical(request["model"]).encode()).hexdigest() != request["review_sha256"]:
        raise ValueError("Model review fingerprint mismatch.")
    result = {key: request[key] for key in ("protocol", "operation", "job_id", "review_sha256", "device")}
    result.update(executable=sys.executable, python=platform.python_version(), platform=sys.platform,
                  versions={}, inventory_sha256=None, check="unavailable", message=None, smoke=None,
                  patient_data_used=predicting, inference_ready=False)
    if predicting:
        result["prediction"] = None
    if batch:
        result.update(setup_reused=False, setup_origin=None)
    try:
        validate_deployment(request["model"])
        result["versions"] = {name: importlib.metadata.version(name) for name in PACKAGES}
        result["inventory_sha256"] = inventory(files=True) if batch else inventory()
        if predicting:
            if result["versions"]["nnunetv2"] != "2.8.1":
                raise ValueError("Reference prediction currently requires the reviewed nnunetv2 2.8.1 API.")
            prior = request.get('setup')
            if prior and any(prior[k] != result[k] for k in ('python', 'platform', 'versions', 'inventory_sha256')):
                prior = None
            options = {'prior': prior['smoke'] if prior else None} if batch else {}
            result["smoke"], predictor = smoke(request["model"]["component"], request["device"], return_predictor=True, **options)
            if batch and prior and result['smoke'] is prior['smoke']:
                result.update(setup_reused=True, setup_origin=prior['qualified_job_id'])
            result["prediction"] = predict(request, predictor)
        else:
            if (request["model"]["component"]["adapter"].get("trainer") == "nnUNetTrainer_100epochs"
                    and result["versions"]["nnunetv2"] != "2.8.1"):
                raise ValueError("The 100-epoch trainer requires the reviewed nnunetv2 2.8.1 runtime.")
            result["smoke"] = smoke(request["model"]["component"], request["device"])
        if (inventory(files=True) if batch else inventory()) != result["inventory_sha256"]:
            raise ValueError("Installed dependency inventory changed during model testing.")
        result["check"] = "prediction_passed" if predicting else "model_smoke_passed"
    except Exception as error:
        if batch:
            result.update(setup_reused=False, setup_origin=None)
        result["smoke"] = None
        if predicting:
            result["prediction"] = None
        message = f"{type(error).__name__}: {error}"
        if isinstance(error, MemoryError):
            message = f"Host memory allocation failed during {request['operation']}. {message}"
        elif "cuda" in message.lower() and "out of memory" in message.lower():
            message = f"Insufficient GPU memory on {request['device']} for the reviewed model patch. {message}"
        result["message"] = message[:2048]
    data = canonical(result).encode()
    if len(data) > 32768:
        raise ValueError("Model-test response exceeds limit.")
    with Path("result.tmp").open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace("result.tmp", "result.json")


if __name__ == "__main__":
    main()
