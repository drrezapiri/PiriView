"""Read-only model reviews and private, byte-verified qualification staging."""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import stat

from piriview.ai.contracts import ModelPackage, record_digest
from piriview.ai.execution.preflight import inspect_package
from piriview.ai.registry import InstallationState, IntegrityState


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


@dataclass(frozen=True)
class ModelReview:
    install_id: str
    component_id: str
    description_json: str

    @property
    def sha256(self):
        return hashlib.sha256(self.description_json.encode()).hexdigest()

    @property
    def description(self):
        return json.loads(self.description_json)


def review_model(registry, install_id, component_id):
    """Drafts may be tested, but never promoted or enabled by this operation."""
    report = inspect_package(registry, install_id)
    record = registry.load_record(install_id)
    entry = registry.get_entry(install_id)
    if (entry.state not in {InstallationState.INSTALLED, InstallationState.DRAFT}
            or entry.integrity is not IntegrityState.VERIFIED
            or entry.package_sha256 != report.package_sha256
            or record_digest(record) != report.package_sha256
            or isinstance(record, ModelPackage) and not entry.enabled):
        raise ValueError("The installation changed or is unavailable; verify and review it again.")
    check = next((c for c in report.components if c.component_id == component_id), None)
    component = next((c for c in record.components if c.component_id == component_id), None)
    if check is None or check.problems or component is None or check.artifacts_verified != len(component.artifacts):
        raise ValueError("Complete component preparation first: " + "; ".join(check.problems if check else ("Unknown component",)))
    component = next(c for c in record.components if c.component_id == component_id)
    description = {"package_sha256": entry.package_sha256, "component": component.to_dict()}
    metadata = record.registry_metadata if isinstance(record, ModelPackage) else None
    if metadata is not None:
        description["engine_id"] = metadata.engine_id
        from piriview.ai.contracts.common import thaw_json
        description["deployment"] = thaw_json(metadata.details["deployment"])
    return ModelReview(install_id, component_id, canonical(description))


def check_review(registry, review):
    current = review_model(registry, review.install_id, review.component_id)
    if current != review:
        raise ValueError("Model files or declarations changed since review; review and trust the new bytes.")


def stage_model(registry, review, directory, cancel):
    """Never deserialize a managed checkpoint; copy to the owned job with hashes."""
    check_review(registry, review)
    for artifact in review.description["component"]["artifacts"]:
        source = registry.resolve_artifact(review.install_id, artifact["artifact_id"])
        info = source.lstat()
        if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("A model artifact became a link or nonregular file.")
        if not 0 < artifact["size_bytes"] <= 4 * 1024**3:
            raise ValueError("Model artifact exceeds the 4 GiB qualification limit.")
        digest, size = hashlib.sha256(), 0
        from .model_worker import staged_artifact_name
        target = Path(directory) / staged_artifact_name(review.description["component"], artifact)
        with source.open("rb") as src, target.open("xb") as dst:
            while block := src.read(1024**2):
                if cancel.is_set():
                    raise ValueError("Cancelled during model staging.")
                size += len(block)
                if size > artifact["size_bytes"]:
                    raise ValueError("Model artifact grew during staging.")
                digest.update(block)
                dst.write(block)
        if size != artifact["size_bytes"] or digest.hexdigest() != artifact["sha256"]:
            raise ValueError("Model bytes changed during staging; no checkpoint was loaded.")


def validate_model_result(result, request, interpreter, directory):
    # Recheck the private bytes after the entire worker tree has stopped, before
    # interpreting its claimed output shape or accepting any historical evidence.
    for artifact in request["model"]["component"]["artifacts"]:
        from .model_worker import staged_artifact_name
        path = directory / staged_artifact_name(request["model"]["component"], artifact)
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("Staged artifact is no longer a regular file.")
        if info.st_size != artifact["size_bytes"]:
            raise ValueError("Staged artifact size changed during model testing.")
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            while block := stream.read(1024**2):
                digest.update(block)
        if digest.hexdigest() != artifact["sha256"]:
            raise ValueError("Staged artifact bytes changed during model testing.")
    keys = {"protocol", "operation", "job_id", "review_sha256", "device", "executable", "python", "platform",
            "versions", "inventory_sha256", "check", "message", "smoke", "patient_data_used", "inference_ready"}
    if not isinstance(result, dict) or set(result) != keys:
        raise ValueError("Invalid model-test response schema.")
    if type(result["protocol"]) is not int or any(result[k] != request[k] for k in
            ("protocol", "operation", "job_id", "review_sha256", "device")):
        raise ValueError("Model-test response identity mismatch.")
    if result["patient_data_used"] is not False or result["inference_ready"] is not False:
        raise ValueError("Unexpected inference or patient-data claim.")
    for key in ("executable", "python", "platform"):
        if not isinstance(result[key], str) or not 1 <= len(result[key]) <= 4096:
            raise ValueError("Invalid runtime identity.")
    if Path(result["executable"]).resolve() != interpreter.resolve():
        raise ValueError("Wrong model-test interpreter.")
    versions = result["versions"]
    packages = {"torch", "nnunetv2", "dynamic-network-architectures", "numpy", "scipy", "SimpleITK"}
    if (not isinstance(versions, dict) or set(versions) - packages or
            any(not isinstance(v, str) or not 1 <= len(v) <= 128 for v in versions.values())):
        raise ValueError("Invalid model-test software inventory.")
    if result["check"] == "unavailable":
        if result["smoke"] is not None or not isinstance(result["message"], str) or not 1 <= len(result["message"]) <= 2048:
            raise ValueError("Invalid model-test failure report.")
        return
    digest = result["inventory_sha256"]
    if (result["check"] != "model_smoke_passed" or result["message"] is not None or set(versions) != packages
            or not isinstance(digest, str) or len(digest) != 64 or set(digest) - set("0123456789abcdef")):
        raise ValueError("Invalid model-test qualification claim.")
    smoke = result["smoke"]
    if not isinstance(smoke, dict) or set(smoke) != {"hardware", "output_shape", "dtype", "finite", "trainer", "peak_cuda_bytes"}:
        raise ValueError("Invalid synthetic forward evidence.")
    component = request["model"]["component"]
    plans = json.loads((directory / "plans").read_text(encoding="utf-8"))
    patch = plans["configurations"][component["adapter"]["configuration"]]["patch_size"]
    from .model_worker import SUPPORTED_TRAINERS
    trainer = component["adapter"].get("trainer", "nnUNetTrainer")
    if trainer not in SUPPORTED_TRAINERS or (trainer == "nnUNetTrainer_100epochs" and versions["nnunetv2"] != "2.8.1"):
        raise ValueError("Unsupported trainer or nnU-Net runtime for this checkpoint.")
    expected = [1, len(component["outputs"][0]["labels"]), *patch]
    if (smoke["output_shape"] != expected or any(type(v) is not int for v in smoke["output_shape"])
            or smoke["finite"] is not True or smoke["dtype"] != "float32" or smoke["trainer"] != trainer):
        raise ValueError("Synthetic forward shape, labels or numeric evidence mismatch.")
    hardware = smoke["hardware"]
    if not isinstance(hardware, dict) or set(hardware) != {"type", "name", "logical_cpus", "index", "uuid", "total_memory", "capability", "cuda_runtime", "cudnn"}:
        raise ValueError("Invalid device evidence.")
    cuda = request["device"].startswith("cuda:")
    if hardware["type"] != ("cuda" if cuda else "cpu") or not isinstance(hardware["name"], str) or not 1 <= len(hardware["name"]) <= 512:
        raise ValueError("Selected device and reported device differ.")
    if cuda:
        if (type(hardware["index"]) is not int or hardware["index"] != int(request["device"].split(":")[1])
                or type(hardware["total_memory"]) is not int or hardware["total_memory"] <= 0
                or type(smoke["peak_cuda_bytes"]) is not int or smoke["peak_cuda_bytes"] <= 0
                or not isinstance(hardware["uuid"], str) or not 1 <= len(hardware["uuid"]) <= 256
                or not isinstance(hardware["capability"], list) or len(hardware["capability"]) != 2
                or any(type(v) is not int or v < 0 for v in hardware["capability"])):
            raise ValueError("Missing exact CUDA device evidence.")
    elif any(hardware[k] is not None for k in ("index", "uuid", "total_memory", "capability")) or smoke["peak_cuda_bytes"] is not None:
        raise ValueError("Unexpected CUDA qualification claim for CPU.")
