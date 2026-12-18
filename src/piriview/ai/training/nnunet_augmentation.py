"""PiriView runtime integration with the separately installed nnU-Net trainer."""

# Upstream interface and behavior reference: nnU-Net v2.8.1, Apache-2.0.
# Copyright [2019] [Division of Medical Image Computing, German Cancer Research Center
# (DKFZ), Heidelberg, Germany]
# PiriView modifications and additions, 2026 Reza Piri (GPL-3.0-only).
# Transform hooks combine custom recipes with upstream mask and target
# formatting conventions. Worker seeds derive from the saved fold settings.
# Preserve upstream terms for any adapted material. See THIRD_PARTY_NOTICES.md
# and licenses/nnUNet-2.8.1.txt in the distribution.


import inspect
import random

from .augmentation import AugmentationConfiguration, provenance, summary, OPERATIONS


def configure_trainer(trainer, payload, effective_path=None):
    """Instance hooks leave the stock trainer class/checkpoint inference name intact."""
    import numpy as np
    import torch
    from .array_augmentation import RecipeTransform, SeededTransform

    configuration = AugmentationConfiguration.from_dict(payload["configuration"])
    manager = getattr(trainer, "configuration_manager", None)
    dimensions = len(manager.patch_size) if manager is not None else 3
    validate_local(configuration, trainer=trainer.__class__.__name__, dimensions=dimensions)
    fold = int(trainer.fold)
    seed = configuration.fold_seed(fold)
    if (
        payload.get("fold_seed") != seed
        or payload.get("fingerprint") != configuration.fingerprint
    ):
        raise ValueError("Augmentation snapshot seed/fingerprint mismatch")
    if getattr(trainer, "is_cascaded", False) or getattr(trainer, "is_ddp", False):
        raise ValueError(
            "Local augmentation does not support cascaded or distributed trainers"
        )
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)
    native = trainer.get_training_transforms
    signature = inspect.signature(native)
    required = {
        "patch_size",
        "deep_supervision_scales",
        "use_mask_for_norm",
        "is_cascaded",
        "regions",
        "ignore_label",
    }
    if not required <= set(signature.parameters):
        raise ValueError("Installed nnU-Net training-transform API is unsupported")

    def transforms(*args, **kwargs):
        arguments = signature.bind(*args, **kwargs)
        arguments.apply_defaults()
        values = arguments.arguments
        if configuration.mode == "engine_default":
            result = native(*args, **kwargs)
            print("Effective native augmentation: " + repr(result), flush=True)
        else:
            from batchgeneratorsv2.transforms.utils.compose import ComposeTransforms
            from batchgeneratorsv2.transforms.utils.nnunet_masking import (
                MaskImageTransform,
            )

            # Validation formatting supplies ONLY label cleanup, region conversion
            # and deep supervision; no default training stochastic stack survives.
            tail = trainer.get_validation_transforms(
                values["deep_supervision_scales"],
                is_cascaded=False,
                foreground_labels=values.get("foreground_labels"),
                regions=values["regions"],
                ignore_label=values["ignore_label"],
            )
            pieces = [RecipeTransform(configuration, values["patch_size"])]
            mask = values["use_mask_for_norm"]
            if mask is not None and any(mask):
                pieces.append(
                    MaskImageTransform(
                        apply_to_channels=[i for i, v in enumerate(mask) if v],
                        channel_idx_in_seg=0,
                        set_outside_to=0,
                    )
                )
            pieces.append(tail)
            result = ComposeTransforms(pieces)
            trainer.inference_allowed_mirroring_axes = None
            print(
                "Effective augmentation: PiriView recipe only; mandatory target formatting follows.",
                flush=True,
            )
        if effective_path is not None:
            import json
            from .folds import atomic_json, safe_path

            path = safe_path(effective_path)
            value = json.loads(path.read_text(encoding="utf-8"))
            if (value.get("augmentation") or {}).get(
                "fingerprint"
            ) != configuration.fingerprint:
                raise ValueError("Recorded augmentation snapshot changed")
            value["augmentation"]["effective_transforms"] = repr(result)
            value["augmentation"]["backend_versions"] = {}
            from importlib.metadata import version

            for package in ("nnunetv2", "batchgeneratorsv2", "numpy", "scipy", "torch"):
                value["augmentation"]["backend_versions"][package] = version(package)
            atomic_json(path, value)
        return SeededTransform(result)

    trainer.get_training_transforms = transforms
    # The installed augmenter otherwise seeds workers from entropy (seeds=None).
    trainer_module = inspect.getmodule(trainer.__class__)
    get_loaders = trainer.get_dataloaders
    if trainer_module is None or not hasattr(
        trainer_module, "NonDetMultiThreadedAugmenter"
    ):
        raise ValueError("Installed nnU-Net worker-seeding API is unsupported")

    def loaders():
        original = trainer_module.NonDetMultiThreadedAugmenter
        counter = 0

        def seeded(*args, **kwargs):
            nonlocal counter
            workers = kwargs.get("num_processes")
            if type(workers) is not int or workers < 1:
                raise ValueError("Unsupported nnU-Net augmentation worker count")
            kwargs["seeds"] = [
                int(np.random.SeedSequence([seed, counter, i]).generate_state(1)[0])
                for i in range(workers)
            ]
            counter += 1
            return original(*args, **kwargs)

        trainer_module.NonDetMultiThreadedAugmenter = seeded
        try:
            return get_loaders()
        finally:
            trainer_module.NonDetMultiThreadedAugmenter = original

    trainer.get_dataloaders = loaders
    print(
        "Augmentation "
        + effective_summary(configuration)
        + f"\nFold {fold} derived seed: {seed}",
        flush=True,
    )
    print(provenance(configuration)["determinism"], flush=True)


def snapshot(configuration, fold):
    if configuration is None:
        return None
    return {
        **provenance(configuration),
        "fold_seed": configuration.fold_seed(fold),
        "summary": effective_summary(configuration),
    }


def validate_local(
    configuration,
    *,
    trainer="nnUNetTrainer",
    input_types=("image",),
    output_types=("segmentation",),
    dimensions=3,
):
    if dimensions not in (2, 3):
        raise ValueError("Local augmentation requires a supported 2D/3D network plan")
    if configuration is None:
        return
    if trainer != "nnUNetTrainer":
        raise ValueError(
            "augmentation supports the native nnUNetTrainer only; custom trainers must advertise a verified augmentation mapping"
        )
    if (
        not input_types
        or any(t != "image" for t in input_types)
        or not output_types
        or any(t != "segmentation" for t in output_types)
    ):
        raise ValueError(
            "Local augmentation requires aligned Image inputs and Segmentation targets; case-field/regression patterns are unsupported"
        )
    from .array_augmentation import EXECUTORS

    for operation in configuration.operations:
        OPERATIONS.get(operation.operation_id)
        if operation.operation_id not in EXECUTORS:
            raise ValueError("Unsupported backend operation: " + operation.operation_id)


def effective_summary(configuration):
    text = summary(configuration)
    if configuration is not None and configuration.mode == "engine_default":
        text += "\nNative nnU-Net: rotation p=0.2 (3D ±30°, or plan-dependent 180° / in-plane 2D), scale 0.7–1.4 p=0.2; Gaussian noise standard deviation 0–0.1 p=0.1; blur sigma 0.5–1 voxel p=0.2, p/channel=0.5; brightness/contrast 0.75–1.25 p=0.15; low-resolution scale 0.5–1 p=0.25, p/channel=0.5; inverted gamma 0.7–1.5 p=0.1 and non-inverted gamma p=0.3 (retain statistics); mirror each enabled axis with p=0.5. The native trainer selects anisotropic/in-plane geometry from its patch plan. Exact effective transform parameters are recorded at startup."
    return text
