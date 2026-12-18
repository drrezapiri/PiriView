"""Isolated stdlib launcher for one allowlisted nnU-Net command."""

import json
import subprocess
import time
from pathlib import Path


def main(workspace=None):
    launch_directory = Path.cwd().resolve()
    root = launch_directory if workspace is None else Path(workspace).resolve()
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Invalid explicit TRAIN workspace")
    request = root / "request.json"
    if request.is_symlink() or request.stat().st_size > 131072:
        raise ValueError("Unsafe TRAIN worker request")
    value = json.loads(request.read_text(encoding="utf-8"))
    if (
        set(value) - {"epochs", "resume_checkpoint", "ownership", "augmentation", "representation"}
        != {"protocol", "operation", "argv"}
        or value["protocol"] != 1
    ):
        raise ValueError("Unsupported TRAIN worker request")
    if value["operation"] not in {"plan", "preprocess", "train"}:
        raise ValueError("Unsupported TRAIN operation")
    argv = value["argv"]
    if (
        not isinstance(argv, list)
        or not 2 <= len(argv) <= 32
        or any(
            not isinstance(item, str) or not item or len(item) > 1024 for item in argv
        )
    ):
        raise ValueError("Invalid TRAIN command")
    executable = Path(argv[0])
    expected = (
        "nnUNetv2_plan_and_preprocess.exe"
        if value["operation"] in {"plan", "preprocess"}
        else "nnUNetv2_train.exe"
    )
    if (
        not executable.is_absolute()
        or not executable.is_file()
        or executable.name not in {expected, expected.removesuffix(".exe")}
    ):
        raise ValueError("TRAIN command is not the allowlisted nnU-Net executable")
    epochs = value.get("epochs")
    if value["operation"] == "plan" and "--no_pp" not in argv:
        raise ValueError("Configuration discovery must not run preprocessing")
    if epochs is not None and (
        value["operation"] != "train"
        or type(epochs) is not int
        or not 1 <= epochs <= 100000
    ):
        raise ValueError("Invalid TRAIN epoch override")
    command = argv
    checkpoint = value.get("resume_checkpoint")
    if checkpoint is not None and (
        value["operation"] != "train"
        or not isinstance(checkpoint, str)
        or not Path(checkpoint).is_absolute()
        or not Path(checkpoint).is_file()
        or Path(checkpoint).is_symlink()
        or not Path(checkpoint).resolve().is_relative_to(root)
        or "--c" not in argv
    ):
        raise ValueError("Invalid owned resume checkpoint")
    ownership = value.get("ownership")
    if ownership is not None and (
        value["operation"] != "train"
        or not isinstance(ownership, dict)
        or set(ownership)
        != {"schema_version", "experiment_id", "identity", "fold", "attempt"}
        or ownership["schema_version"] != 1
        or not isinstance(ownership["identity"], str)
        or len(ownership["identity"]) != 64
        or type(ownership["fold"]) is not int
        or type(ownership["attempt"]) is not int
    ):
        raise ValueError("Invalid fold ownership request")
    augmentation = value.get("augmentation")
    if augmentation is not None and (value["operation"] != "train" or not isinstance(augmentation, dict)):
        raise ValueError("Invalid augmentation request")
    representation = value.get("representation")
    if representation is not None and (not isinstance(representation, dict) or
            set(representation) != {"mode", "axis", "field_count", "training_samples", "validation_samples"} or
            representation["mode"] != "selected_slices" or representation["axis"] != "axial" or
            any(type(representation[k]) is not int or not 1 <= representation[k] <= 100000
                for k in ("field_count", "training_samples", "validation_samples"))):
        raise ValueError("Invalid selected-slice representation request")
    if epochs is not None or checkpoint is not None or ownership is not None or augmentation is not None or value["operation"] == "train" and len(argv) >= 4 and argv[2] == "3d_lowres":
        import sys

        command = [
            sys.executable,
            "-I",
            "-u",
            str(Path(__file__).with_name("nnunet_entry.py")),
            str(epochs or 0),
            *(["--checkpoint", checkpoint] if checkpoint is not None else []),
            *(
                ["--owner", json.dumps(ownership, sort_keys=True)]
                if ownership is not None
                else []
            ),
            *(["--augmentation", str(request)] if augmentation is not None else []),
            *(["--"] if checkpoint is not None or ownership is not None or augmentation is not None else []),
            *argv[1:],
        ]
    with (root / "nnunet.log").open("a", encoding="utf-8", errors="replace") as log:
        log.write("\n=== " + value["operation"] + " ===\n")
        log.write("Command: " + subprocess.list2cmdline(command) + "\n")
        if representation is not None:
            log.write(f"Representation: Selected slices from case fields\nAxis: {representation['axis']}\nSelected fields: {representation['field_count']}\nTraining samples: {representation['training_samples']}\nValidation samples: {representation['validation_samples']}\n")
        if value["operation"] == "train" and len(argv) >= 4:
            option = lambda flag: argv[argv.index(flag) + 1] if flag in argv else "Model default"
            plan = option("-p")
            batch = plan.split("Epochs")[0].removeprefix("PiriViewBatch") if plan.startswith("PiriViewBatch") else "Automatic (selected plan)"
            log.write(f"Engine: Local nnU-Net\nConfiguration: {argv[2]}\nFold: {argv[3]}\nTrainer: {option('-tr')}\nPlans: {plan}\nEpochs: {epochs or 'Model default'}\nBatch size: {batch}\nDevice: {option('-device')}\n")
        log.flush()
        child = subprocess.Popen(
            command,
            cwd=launch_directory,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            shell=False,
        )
        # Cooperative request to the direct command first. The parent always
        # terminates/confirms the containing Job Object, including all loaders.
        while child.poll() is None:
            if (root / "cancel.request").is_file():
                child.terminate()
                break
            time.sleep(0.05)
        returncode = child.wait()

    (root / "result.json").write_text(
        json.dumps(
            {
                "protocol": 1,
                "operation": value["operation"],
                "returncode": returncode,
            },
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    return 0 if returncode == 0 else 1


if __name__ == "__main__":
    import sys

    if len(sys.argv) > 2:
        raise ValueError("Invalid TRAIN workspace arguments")
    raise SystemExit(main(sys.argv[1] if len(sys.argv) == 2 else None))
