"""PiriView runtime integration with the separately installed nnU-Net trainer."""

# Upstream interface and behavior reference: nnU-Net v2.8.1, Apache-2.0.
# Copyright [2019] [Division of Medical Image Computing, German Cancer Research Center
# (DKFZ), Heidelberg, Germany]
# PiriView modifications and additions, 2026 Reza Piri (GPL-3.0-only).
# Factory and continuation hooks add epoch overrides, ownership checks and
# refusal of fallback to fresh training. The installed loader still selects files.
# Preserve upstream terms for any adapted material. See THIRD_PARTY_NOTICES.md
# and licenses/nnUNet-2.8.1.txt in the distribution.


import sys


def configure_live_output():
    """Flush complete lines in the trainer AND Windows spawn augmentation workers.

    Spawn imports this main module too. Isolated Python ignores PYTHONUNBUFFERED,
    and multiprocessing does not propagate -u, so configure streams explicitly.
    """
    for stream in (sys.stdout, sys.stderr):
        configure = getattr(stream, "reconfigure", None)
        if configure is not None:
            configure(
                encoding="utf-8",
                errors="replace",
                line_buffering=True,
                write_through=True,
            )


configure_live_output()

from pathlib import Path

_source_root = str(Path(__file__).resolve().parents[3])
if _source_root not in sys.path:
    sys.path.insert(0, _source_root)


def write_checkpoint_evidence(filename, ownership, epoch=None):
    """Called only by the owned trainer after torch.save has completed."""
    import hashlib
    import json
    import os
    import tempfile
    from pathlib import Path

    path = Path(filename)
    if path.is_symlink() or any(p.is_symlink() for p in path.parents):
        raise ValueError("Checkpoint evidence cannot follow symbolic links")
    if not path.is_file():
        return
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    record = dict(
        ownership=ownership,
        filename=path.name,
        size=path.stat().st_size,
        sha256=digest.hexdigest(),
        epoch=epoch,
    )
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=path.parent, prefix=".checkpoint-", delete=False
        ) as stream:
            temporary = Path(stream.name)
            stream.write(json.dumps(record, sort_keys=True).encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path.with_suffix(".piriview.json"))
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def run(
    epochs,
    arguments,
    module=None,
    *,
    resume_checkpoint=None,
    ownership=None,
    augmentation=None,
    effective_augmentation_path=None,
):
    if epochs is not None and (type(epochs) is not int or not 1 <= epochs <= 100000):
        raise ValueError("Invalid epoch override")
    if module is None:
        from nnunetv2.run import run_training as module
    if augmentation is not None:
        from pathlib import Path

        # Fixed PiriView source root also survives Windows spawn imports under -I.
        sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
        from piriview.ai.training.nnunet_augmentation import configure_trainer
        import random
        import numpy as np
        import torch

        seed = augmentation["fold_seed"]
        random.seed(seed)
        np.random.seed(seed)
        torch.manual_seed(seed)
    factory = module.get_trainer_from_args

    def configured_trainer(*args, **kwargs):
        trainer = factory(*args, **kwargs)
        if getattr(trainer, "is_cascaded", False):
            raise ValueError("Cascade training is not enabled by the current PiriView provider")
        manager = getattr(trainer, "configuration_manager", None)
        if manager is not None and getattr(manager, "next_stage_names", None):
            # Native lowres validation otherwise attempts next-stage dataset loads,
            # even when only the standalone lowres representation was prepared.
            # Keep the source plans intact; omit only this run's cascade export.
            manager.configuration.pop("next_stage", None)
            print("PiriView standalone configuration: native next-stage export disabled; cascade execution is deferred.", flush=True)
        if augmentation is not None:
            configure_trainer(trainer, augmentation, effective_augmentation_path)
        if epochs is not None and type(getattr(trainer, "num_epochs", None)) is not int:
            raise ValueError(
                "The installed trainer does not expose a supported epoch count"
            )
        if epochs is not None:
            trainer.num_epochs = epochs
        if ownership is not None:
            from pathlib import Path

            saver = getattr(trainer, "save_checkpoint", None)
            if not callable(saver):
                raise ValueError(
                    "Installed trainer does not expose supported checkpoint ownership"
                )

            def owned_save(filename):
                if (
                    Path(filename).parent.resolve()
                    != Path(trainer.output_folder).resolve()
                ):
                    raise ValueError("Checkpoint is outside the owned fold output")
                saver(filename)
                epoch = getattr(trainer, "current_epoch", None)
                write_checkpoint_evidence(
                    filename, ownership, epoch + 1 if type(epoch) is int else None
                )

            trainer.save_checkpoint = owned_save
        return trainer

    old_loader = None
    if resume_checkpoint is not None:
        import inspect
        from pathlib import Path

        # Verify the installed integration exposes the supported continuation API.
        old_loader = getattr(module, "maybe_load_checkpoint", None)
        if (
            old_loader is None
            or "continue_training" not in inspect.signature(old_loader).parameters
        ):
            raise ValueError(
                "Installed nnU-Net does not expose supported checkpoint continuation"
            )

        def owned_loader(
            trainer, continue_training, validation_only, pretrained_weights_file=None
        ):
            if (
                not continue_training
                or validation_only
                or pretrained_weights_file is not None
            ):
                raise ValueError("Invalid owned continuation request")
            chosen = next(
                (
                    Path(trainer.output_folder) / name
                    for name in (
                        "checkpoint_final.pth",
                        "checkpoint_latest.pth",
                        "checkpoint_best.pth",
                    )
                    if (Path(trainer.output_folder) / name).is_file()
                ),
                None,
            )
            if (
                chosen is None
                or chosen.resolve() != Path(resume_checkpoint).resolve()
                or chosen.is_symlink()
            ):
                raise ValueError(
                    "Owned checkpoint is missing or different; automatic fresh training refused"
                )
            if ownership is not None:
                import hashlib
                import json

                sidecar = chosen.with_suffix(".piriview.json")
                evidence = json.loads(sidecar.read_text(encoding="utf-8"))
                digest = hashlib.sha256()
                with chosen.open("rb") as stream:
                    for block in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(block)
                if (
                    sidecar.is_symlink()
                    or evidence.get("ownership") != ownership
                    or evidence.get("sha256") != digest.hexdigest()
                ):
                    raise ValueError(
                        "Checkpoint ownership/content changed; resume refused"
                    )
            return old_loader(
                trainer, continue_training, validation_only, pretrained_weights_file
            )

        module.maybe_load_checkpoint = owned_loader
    old_arguments = sys.argv
    module.get_trainer_from_args = configured_trainer
    try:
        sys.argv = ["nnUNetv2_train", *arguments]
        if epochs is not None:
            print(f"PiriView saved epoch override: {epochs}", flush=True)
        module.run_training_entry()
    finally:
        module.get_trainer_from_args = factory
        if old_loader is not None:
            module.maybe_load_checkpoint = old_loader
        sys.argv = old_arguments


if __name__ == "__main__":
    epochs = int(sys.argv[1]) or None
    arguments = sys.argv[2:]
    checkpoint = None
    ownership = None
    augmentation = None
    effective_augmentation_path = None
    while arguments[:1] in (["--checkpoint"], ["--owner"], ["--augmentation"]):
        if len(arguments) < 2:
            raise ValueError("Invalid owned entrypoint")
        option, value, arguments = arguments[0], arguments[1], arguments[2:]
        if option == "--checkpoint":
            checkpoint = value
        elif option == "--owner":
            import json

            ownership = json.loads(value)
        else:
            import json
            from pathlib import Path

            augmentation = json.loads(Path(value).read_text(encoding="utf-8"))[
                "augmentation"
            ]
            effective_augmentation_path = (
                Path(value).parent / "piriview_training_runtime.json"
            )
    if arguments[:1] == ["--"]:
        arguments = arguments[1:]
    run(
        epochs,
        arguments,
        resume_checkpoint=checkpoint,
        ownership=ownership,
        augmentation=augmentation,
        effective_augmentation_path=effective_augmentation_path,
    )
