"""Application-owned diagnostic protocol. Never loads model code or weights.

Invoked by absolute path with Python isolated mode; no package installation,
checkpoints, user commands or network operations. Framework qualification is a
separate explicit allowlisted operation, not an import side effect of probing.
"""

import importlib.metadata
import hashlib
import json
import os
from pathlib import Path
import platform
import sys


def main():
    request = json.loads(Path("request.json").read_text(encoding="utf-8"))
    if set(request) != {"protocol", "operation", "job_id"} or request["protocol"] != 1:
        raise ValueError("Invalid diagnostic request")
    if request["operation"] not in {"runtime.probe", "runtime.qualify_cpu", "runtime.qualify_devices", "diagnostic.echo"}:
        raise ValueError("Unsupported diagnostic operation")
    versions = {}
    if request["operation"] != "diagnostic.echo":
        for name in ("nnunetv2", "torch", "numpy", "scipy", "SimpleITK"):
            try:
                versions[name] = importlib.metadata.version(name)
            except importlib.metadata.PackageNotFoundError:
                versions[name] = None
    check, message, device = "not_requested", None, "not_probed"
    inventory = inventory_digest() if request["operation"] != "diagnostic.echo" else None
    if request["operation"] in {"runtime.qualify_cpu", "runtime.qualify_devices"}:
        try:
            if any(value is None for value in versions.values()):
                raise RuntimeError("Required nnunetv2/torch/numpy/scipy/SimpleITK distributions are missing.")
            # Fixed imports only, never a package-supplied module/trainer name.
            import torch
            import numpy  # noqa: F401 -- explicit runtime import qualification
            import scipy  # noqa: F401 -- explicit runtime import qualification
            import SimpleITK  # noqa: F401 -- explicit runtime import qualification
            from nnunetv2.inference.predict_from_raw_data import nnUNetPredictor
            if not callable(getattr(nnUNetPredictor, "initialize_from_trained_model_folder", None)):
                raise RuntimeError("The expected nnU-Net predictor API is unavailable.")
            if request["operation"] == "runtime.qualify_devices":
                from nnunetv2.training.nnUNetTrainer.nnUNetTrainer import nnUNetTrainer
                from nnunetv2.run.run_training import run_training_entry, maybe_load_checkpoint
                from nnunetv2.experiment_planning.plan_and_preprocess_entrypoints import plan_and_preprocess_entry
                if not all(callable(api) for api in (run_training_entry, maybe_load_checkpoint, plan_and_preprocess_entry,
                        getattr(nnUNetTrainer, "run_training", None), getattr(nnUNetTrainer, "save_checkpoint", None))):
                    raise RuntimeError("Expected nnU-Net training/preprocessing/continuation API is unavailable.")
            # Numeric smoke test, not a network, inference, training or checkpoint load.
            if (torch.ones(1, device="cpu", requires_grad=False) + 1).item() != 2:
                raise RuntimeError("PyTorch CPU arithmetic smoke test failed.")
            if inventory_digest() != inventory:
                raise RuntimeError("Installed dependency metadata changed during qualification.")
            check, device = "cpu_smoke_passed", "cpu"
        except Exception as error:
            check, message = "unavailable", f"{type(error).__name__}: {error}"[:2048]
    hardware = qualify_devices() if request["operation"] == "runtime.qualify_devices" and check == "cpu_smoke_passed" else None
    if request["operation"] == "runtime.qualify_devices" and inventory_digest() != inventory:
        raise RuntimeError("Installed dependency metadata changed during device qualification")
    result = {
        "protocol": 1, "job_id": request["job_id"], "operation": request["operation"],
        "python": platform.python_version(), "executable": sys.executable,
        # Python may report no machine type in the minimal Windows environment.
        # Keep that absence explicit; do not infer hardware qualification from it.
        "platform": sys.platform, "machine": platform.machine() or "unknown", "versions": versions,
        "device": device, "model_execution": False,
        "framework_check": check, "framework_message": message,
        "inventory_sha256": inventory,
    }
    if request["operation"] == "runtime.qualify_devices":
        result["hardware"] = hardware
    content = json.dumps(result, allow_nan=False).encode("utf-8")
    if len(content) > 32768:
        raise ValueError("Diagnostic result exceeds limit")
    with Path("result.tmp").open("xb") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace("result.tmp", "result.json")


def qualify_devices():
    """Tiny framework forward/backward tests, not model or dataset qualification."""
    import torch
    devices, errors = [], []
    try:
        count = min(torch.cuda.device_count(), 16) if torch.cuda.is_available() else 0
        for index in range(count):
            try:
                device = torch.device(f"cuda:{index}")
                value = torch.ones(2, device=device, requires_grad=True)
                (value * value).sum().backward()
                torch.cuda.synchronize(device)
                if not torch.equal(value.grad, torch.full_like(value, 2)):
                    raise RuntimeError("CUDA backward arithmetic failed")
                props = torch.cuda.get_device_properties(index)
                devices.append({"device_id": str(device), "name": props.name[:256],
                                "memory_bytes": props.total_memory})
                del value
                with torch.cuda.device(index):
                    torch.cuda.empty_cache()
            except Exception as error:
                errors.append(f"GPU {index}: {type(error).__name__}: {error}"[:1024])
    except Exception as error:
        errors.append(f"CUDA: {type(error).__name__}: {error}"[:1024])
    return {"cpu_available": True, "cuda_devices": devices, "errors": errors}


def inventory_digest():
    inventory = sorted((str(item.metadata.get("Name", "")), item.version)
                       for item in importlib.metadata.distributions())
    if len(inventory) > 4096:
        raise ValueError("Installed distribution inventory exceeds limit")
    return hashlib.sha256(json.dumps(inventory, separators=(",", ":")).encode()).hexdigest()


if __name__ == "__main__":
    main()
