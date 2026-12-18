"""nnU-Net v2 adapter: TRAIN binding, native data staging and CLI translation."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from dataclasses import dataclass, replace
from functools import lru_cache
from hashlib import sha256
from pathlib import Path, PurePosixPath

import numpy as np

from piriview.ai.contracts import TargetCompleteness, TargetRole
from piriview.ai.contracts.common import canonical_json
from piriview.ai.experiments import ExperimentDataset, verify_portable_dataset
from piriview.ai.training.pipeline import (
    read_single_model_pipeline,
)
from piriview.project.serializer import ProjectSerializer
from piriview.project.service import prepare_workspace
from piriview.project.sources import SourceResolver
from piriview.segmentation.exporting import _write_nifti
from piriview.segmentation.training_export import _write_scalar


def _sha(path):
    digest = sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _image_affine(dataset):
    geometry = dataset.mpr_geometry
    if geometry is None:
        raise ValueError("nnU-Net requires a regular scalar image grid")
    affine = np.eye(4)
    affine[:3, :3] = np.column_stack(
        (geometry.column_step, geometry.row_step, geometry.slice_step)
    )
    affine[:3, 3] = geometry.origin
    return affine


def _safe_folder_name(settings):
    return f"Dataset{settings.dataset_number:03d}_{settings.dataset_name}"


def selected_manifest_path(engine, dataset, pipeline):
    """The exact derived raw-sample manifest, never a broad output scan."""
    _, _, settings = read_single_model_pipeline(pipeline)
    if settings.preprocessing_directory:
        version = engine.status().version
        if not version:
            raise ValueError("Diagnose the Local nnU-Net engine before reading selected samples")
        root = Path(settings.preprocessing_directory) / engine.backend.preprocessing_fingerprint(
            dataset, pipeline, version)
    elif settings.preprocessing_source:
        root = Path(settings.preprocessing_source)
    else:
        root = Path(settings.output_directory)
    return root / "piriview_train_input.json"


@dataclass(frozen=True)
class NNUNetWorkspace:
    root: Path
    raw: Path
    preprocessed: Path
    results: Path
    dataset_folder: str
    train_cases: tuple[str, ...]
    validation_cases: tuple[str, ...]
    log_path: Path
    shared_cache: bool = False


class NNUNetBackendAdapter:
    """The only code that understands nnU-Net paths, command names and env vars."""

    @staticmethod
    def _binding_identity(binding):
        # Versioned plan persistence must not invalidate compatible legacy caches.
        value = binding.to_dict()
        if binding.fold_plan is not None:
            value["fold_plan"] = binding.fold_plan.identity_dict()
        return value

    def validate(self, dataset, pipeline):
        if not isinstance(dataset, ExperimentDataset):
            raise TypeError("Import an independent portable Dataset first")
        binding, recipe, settings = read_single_model_pipeline(pipeline)
        snapshot = dataset.snapshot
        if (
            binding.dataset_id != snapshot.dataset_id
            or binding.revision != snapshot.revision
            or binding.content_sha256 != snapshot.content_sha256
            or binding.manifest_sha256 != dataset.manifest_sha256
        ):
            raise ValueError(
                "TRAIN Dataset stage does not reference the current imported Dataset"
            )
        if recipe.augmentation != "none" and settings.augmentation is None:
            raise ValueError(
                "Legacy training_mirror is not an augmentation recipe; save augmentation in the Augmentation view"
            )
        from .nnunet_augmentation import validate_local
        validate_local(settings.augmentation, trainer=settings.trainer,
                       dimensions=2 if settings.configuration == "2d" else 3)
        from .nnunet_catalog import SUPPORTED
        if recipe.dimensionality != "3d" or settings.configuration not in SUPPORTED:
            raise ValueError(
                "Local nnU-Net requires complete native 3D cases and a supported configuration; cascade execution is deferred"
            )
        if settings.representation_mode == "selected_slices":
            from piriview.ai.contracts.task import discover_variables
            fields = {v.variable_id: v for v in discover_variables(snapshot)}
            if any(field not in fields or fields[field].value_type != "text"
                   for field in settings.slice_field_ids):
                raise ValueError("Selected slices require existing Text case fields")
        if recipe.normalization != "training_zscore":
            raise ValueError(
                "Local nnU-Net requires the explicit training-only z-score preprocessing declaration"
            )
        output_value = Path(settings.output_directory).expanduser()
        if output_value.is_symlink():
            raise ValueError("TRAIN output cannot be a symbolic link")
        output = output_value.resolve()
        if output == dataset.path or output.is_relative_to(dataset.path):
            raise ValueError(
                "TRAIN output must remain outside the immutable portable Dataset"
            )
        return binding, recipe, settings

    def materialize(self, dataset, pipeline, cancel=None, *, backend_version=None):
        binding, recipe, settings = self.validate(dataset, pipeline)
        if settings.preprocessing_source:
            from piriview.ai.contracts.preparation import ExperimentOptions

            from .pipeline import build_single_model_pipeline

            source_options = ExperimentOptions(
                recipe,
                binding.cases,
                binding.seed,
                binding.patient_groups_reviewed,
                settings.preprocessing_source,
                settings.device,
                binding.undeclared_references_reviewed,
                binding.fold_plan,
            )
            source_settings = replace(
                settings,
                output_directory=settings.preprocessing_source,
                preprocessing_source="",
            )
            source_pipeline = build_single_model_pipeline(
                dataset, source_options, source_settings
            )
            return replace(
                self.materialize(dataset, source_pipeline, cancel), shared_cache=True
            )
        from piriview.ai.contracts.preparation import ExperimentOptions
        from piriview.ai.experiments.preparation import validate_preparation

        validate_preparation(
            dataset,
            ExperimentOptions(
                recipe,
                binding.cases,
                binding.seed,
                binding.patient_groups_reviewed,
                settings.output_directory,
                settings.device,
                binding.undeclared_references_reviewed,
                binding.fold_plan,
            ),
            cancel,
        )
        shared = bool(settings.preprocessing_directory)
        if shared:
            if not backend_version:
                raise ValueError(
                    "Diagnose the Local nnU-Net engine before preparing its versioned cache"
                )
            preprocessing_sha = self.preprocessing_fingerprint(
                dataset, pipeline, backend_version
            )
            cache_base = Path(settings.preprocessing_directory)
            if cache_base.is_symlink() or any(
                p.is_symlink() for p in cache_base.parents
            ):
                raise ValueError("Preprocessing cache cannot use symbolic links")
            cache_base.mkdir(parents=True, exist_ok=True)
            output = cache_base / preprocessing_sha
        else:
            output_value = Path(settings.output_directory).expanduser()
            if output_value.is_symlink():
                raise ValueError("TRAIN output cannot be a symbolic link")
            output = output_value.resolve()
            preprocessing_sha = sha256(
                canonical_json(
                    {
                        "dataset": self._binding_identity(binding),
                        "recipe": recipe.to_dict(),
                        "dataset_number": settings.dataset_number,
                        "dataset_name": settings.dataset_name,
                        "configuration": settings.configuration,
                        "plans_identifier": settings.plans_identifier,
                        **({"representation_mode": settings.representation_mode,
                            "slice_field_ids": settings.slice_field_ids}
                           if settings.representation_mode != "whole_volume" else {}),
                    }
                )
            ).hexdigest()
        if output.exists():
            workspace = self._existing_workspace(output, settings, preprocessing_sha)
            return self._with_assignments(workspace, binding) if shared else workspace
        if not output.parent.is_dir():
            raise ValueError("Choose a new TRAIN output under an existing directory")
        with tempfile.TemporaryDirectory(
            prefix=".piriview-train-", dir=output.parent
        ) as temporary:
            root = Path(temporary)
            raw = root / "nnUNet_raw"
            preprocessed = root / "nnUNet_preprocessed"
            results = root / "nnUNet_results"
            raw.mkdir()
            preprocessed.mkdir()
            results.mkdir()
            folder = _safe_folder_name(settings)
            dataset_root = raw / folder
            images = dataset_root / "imagesTr"
            labels = dataset_root / "labelsTr"
            images.mkdir(parents=True)
            labels.mkdir()
            staged = (self._write_selected_cases(dataset, binding, recipe, settings,
                                                 images, labels, cancel)
                      if settings.representation_mode == "selected_slices" else
                      self._write_cases(dataset, binding, recipe, images, labels, cancel))
            dataset_json = {
                # Non-CT modality names select nnU-Net's training-statistics
                # ZScoreNormalization. Preserve source channel IDs in our manifest.
                "channel_names": {
                    str(i): f"PiriViewZScore_{name}"
                    for i, name in enumerate(recipe.channels)
                },
                "labels": {
                    "background": 0,
                    **{name: i for i, name in enumerate(recipe.labels, 1)},
                    **({"ignore": len(recipe.labels) + 1}
                       if staged.get("ignore_label") else {}),
                },
                "numTraining": len(staged["train"]) + len(staged["validation"]),
                "file_ending": ".nii.gz",
            }
            (dataset_root / "dataset.json").write_text(
                json.dumps(dataset_json, indent=2, ensure_ascii=False), encoding="utf-8"
            )
            files = {
                path.relative_to(raw).as_posix(): _sha(path)
                for path in sorted(dataset_root.rglob("*"))
                if path.is_file()
            }
            manifest = {
                "schema_version": 1,
                "preprocessing_sha256": preprocessing_sha,
                "dataset_content_sha256": dataset.snapshot.content_sha256,
                "dataset_manifest_sha256": dataset.manifest_sha256,
                "dataset_folder": folder,
                "case_mapping": staged,
                "raw_files": files,
            }
            (root / "piriview_train_input.json").write_text(
                json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8"
            )
            # Detect a concurrent portable-package change before publishing staged data.
            verify_portable_dataset(dataset, cancel)
            if output.exists() or output.is_symlink():
                raise FileExistsError(
                    "TRAIN output appeared while staging; nothing was replaced"
                )
            os.rename(root, output)
        workspace = self._existing_workspace(output, settings, preprocessing_sha)
        return self._with_assignments(workspace, binding) if shared else workspace

    def _write_cases(self, dataset, binding, recipe, images, labels, cancel):
        selections = {case.case_id: case for case in binding.cases}
        if set(selections) != {case.case_id for case in dataset.snapshot.cases}:
            raise ValueError("TRAIN Dataset stage must account for every snapshot case")
        mapping = {"train": [], "validation": [], "held_out": []}
        positives = {name: 0 for name in recipe.labels}
        patient_partitions = {}
        for index, (record, detail, location) in enumerate(
            zip(
                dataset.snapshot.cases,
                dataset.snapshot.metadata["cases"],
                dataset.locations,
            ),
            1,
        ):
            if cancel is not None and cancel.is_set():
                raise ValueError("TRAIN input staging cancelled")
            selection = selections[record.case_id]
            target = record.targets.get("labels")
            if target is None or target.role is TargetRole.PREDICTION:
                raise ValueError(
                    f"{detail['case_name']}: predictions cannot be training references"
                )
            if selection.partition != "excluded" and target.completeness not in {
                TargetCompleteness.COMPLETE_POSITIVE,
                TargetCompleteness.COMPLETE_NEGATIVE,
            }:
                if target.completeness is not TargetCompleteness.UNSPECIFIED:
                    raise ValueError(
                        f"{detail['case_name']}: Local nnU-Net requires a complete 3D reference"
                    )
            if selection.partition != "excluded":
                previous = patient_partitions.setdefault(
                    record.patient_group_id or record.case_id, selection.partition
                )
                if previous != selection.partition:
                    raise ValueError("Related studies cannot cross TRAIN partitions")
            if selection.partition in {"excluded", "test", "external"}:
                mapping["held_out"].append(record.case_id)
                continue
            if selection.partition not in {"train", "validation"}:
                raise ValueError(
                    "Local nnU-Net supports reviewed train/validation inputs and held-out test/external cases"
                )
            checkpoint, overrides = location
            document = ProjectSerializer.load(checkpoint)
            resolver = SourceResolver(document.sources, checkpoint, cancel=cancel)
            for key, source in overrides:
                resolver.locate(key, source)
            prepared = prepare_workspace(document, resolver)
            by_channel = {item["channel_id"]: item for item in detail["inputs"]}
            if any(name not in by_channel for name in recipe.channels):
                raise ValueError(
                    f"{detail['case_name']}: a configured channel is missing"
                )
            datasets = []
            for channel in recipe.channels:
                dataset_id = by_channel[channel]["dataset_id"]
                image = prepared.imaging.loaded_dataset(
                    dataset_id
                ) or prepared.imaging.load_series(dataset_id)
                datasets.append(image)
            affine, shape = _image_affine(datasets[0]), tuple(datasets[0].shape)
            if any(
                tuple(image.shape) != shape
                or not np.allclose(_image_affine(image), affine, atol=1e-5, rtol=0)
                for image in datasets[1:]
            ):
                raise ValueError(
                    f"{detail['case_name']}: configured channels do not share one native grid"
                )
            from piriview.ai.experiments.targets import selected_target_mask

            mask = selected_target_mask(
                document,
                selection,
                recipe.labels,
                allow_subset=binding.fold_plan is not None,
            )
            if (
                mask is None
                or tuple(mask.values.shape) != shape
                or not np.allclose(mask.affine, affine, atol=1e-5, rtol=0)
            ):
                raise ValueError(
                    f"{detail['case_name']}: reference segmentation is missing or not on the image grid"
                )
            names = {label.name: label.value for label in mask.labels}
            if any(name not in names for name in recipe.labels):
                raise ValueError(f"{detail['case_name']}: configured label is missing")
            remapped = np.zeros(mask.values.shape, dtype=np.uint16)
            known = {0}
            for value, name in enumerate(recipe.labels, 1):
                source_value = names[name]
                known.add(source_value)
                remapped[mask.values == source_value] = value
                if selection.partition == "train":
                    positives[name] += int(
                        np.count_nonzero(mask.values == source_value)
                    )
            if {
                int(value) for value in np.unique(mask.values)
            } - known and binding.fold_plan is None:
                raise ValueError(
                    f"{detail['case_name']}: unmapped labels cannot become background"
                )
            case_name = f"pv_{index:04d}"
            for channel_index, image in enumerate(datasets):
                _write_scalar(
                    images / f"{case_name}_{channel_index:04d}.nii.gz",
                    image.volume,
                    affine,
                )
            _write_nifti(labels / f"{case_name}.nii.gz", remapped, mask)
            mapping[selection.partition].append(case_name)
        if not mapping["train"] or not mapping["validation"]:
            raise ValueError(
                "Local nnU-Net requires at least one reviewed train and validation case"
            )
        if any(count == 0 for count in positives.values()):
            raise ValueError("Every configured label needs a positive training example")
        return mapping

    def _write_selected_cases(self, dataset, binding, recipe, settings, images, labels, cancel):
        """Stage one singleton-depth 3D NIfTI per selected axial sample.

        nnU-Net v2's 2D configuration consumes 3D case files and slices the first
        array axis internally. A depth-one derived case therefore exposes exactly
        one sample; no installed package or data loader is changed.
        """
        from piriview.ai.experiments.targets import selected_target_mask
        from .selected_slices import parse_slice, extract_slice

        selected = {case.case_id: case for case in binding.cases}
        if set(selected) != {case.case_id for case in dataset.snapshot.cases}:
            raise ValueError("Selected-slice Dataset stage must account for every case")
        mapping = {"train": [], "validation": [], "held_out": [], "case_samples": {}}
        positives = {name: 0 for name in recipe.labels}
        ignore_seen = False
        field_ids = tuple(value.removeprefix("field:") for value in settings.slice_field_ids)
        patient_partitions = {}
        for record, detail, location in zip(dataset.snapshot.cases, dataset.snapshot.metadata["cases"], dataset.locations):
            if cancel is not None and cancel.is_set():
                raise ValueError("Selected-slice staging cancelled")
            partition = selected[record.case_id].partition
            if partition in {"excluded", "test", "external"}:
                mapping["held_out"].append(record.case_id)
                continue
            if partition not in {"train", "validation"}:
                raise ValueError(f"{detail['case_name']}: invalid selected-slice partition")
            patient = record.patient_group_id or record.case_id
            previous = patient_partitions.setdefault(patient, partition)
            if previous != partition:
                raise ValueError("Related studies cannot cross TRAIN partitions")
            checkpoint, overrides = location
            document = ProjectSerializer.load(checkpoint)
            resolver = SourceResolver(document.sources, checkpoint, cancel=cancel)
            for key, source in overrides:
                resolver.locate(key, source)
            prepared = prepare_workspace(document, resolver)
            channels = {item["channel_id"]: item for item in detail["inputs"]}
            if not recipe.channels or any(name not in channels for name in recipe.channels):
                raise ValueError(f"{detail['case_name']}: missing configured image channel")
            volumes = []
            for name in recipe.channels:
                key = channels[name]["dataset_id"]
                image = prepared.imaging.loaded_dataset(key) or prepared.imaging.load_series(key)
                volumes.append(image)
            affine, shape = _image_affine(volumes[0]), tuple(volumes[0].shape)
            if any(tuple(v.shape) != shape or not np.allclose(_image_affine(v), affine, rtol=0, atol=1e-5) for v in volumes[1:]):
                raise ValueError(f"{detail['case_name']}: selected image channels are not aligned")
            mask = selected_target_mask(document, selected[record.case_id], recipe.labels,
                                        allow_subset=binding.fold_plan is not None)
            if mask is None or tuple(mask.values.shape) != shape or not np.allclose(mask.affine, affine, rtol=0, atol=1e-5):
                raise ValueError(f"{detail['case_name']}: selected-slice target is not aligned")
            names = {label.name: label.value for label in mask.labels}
            if any(name not in names for name in recipe.labels):
                raise ValueError(f"{detail['case_name']}: missing configured label")
            ignored = [label.value for label in mask.labels
                       if label.name.casefold() in {"ignore", "ignored", "void"}]
            if len(set(ignored)) > 1 or (ignored and ignored[0] in {0, *(names[name] for name in recipe.labels)}):
                raise ValueError(f"{detail['case_name']}: ambiguous ignore label")
            known = {0, *(names[name] for name in recipe.labels), *ignored}
            if set(int(v) for v in np.unique(mask.values)) - known:
                raise ValueError(f"{detail['case_name']}: unmapped labels cannot become background")
            remapped = np.zeros(shape, dtype=np.uint16)
            for value, name in enumerate(recipe.labels, 1):
                remapped[mask.values == names[name]] = value
            if ignored:
                remapped[mask.values == ignored[0]] = len(recipe.labels) + 1
                ignore_seen = True
            mapping["case_samples"][record.case_id] = []
            for field_id in field_ids:
                field = next((f for f in detail.get("case_fields", ()) if f["field_id"] == field_id), None)
                if field is None or field.get("kind") != "text":
                    raise ValueError(f"{detail['case_name']}: selected field {field_id} is not Text")
                value = field.get("value")
                if value is None or value == "":
                    continue
                try:
                    item = parse_slice(value, case_id=detail["batch_case_id"], field_id=field_id,
                                       image_id=recipe.channels[0],
                                       source_sha256=channels[recipe.channels[0]]["content_sha256"],
                                       shape=shape, affine=affine)
                except ValueError as error:
                    raise ValueError(f"{detail['case_name']} / {field['name']}: {error}") from error
                if item.axis != "axial":
                    raise ValueError("Selected-slice nnU-Net 2D currently supports axial source slices only")
                slice_affine = affine.copy()
                slice_affine[:3, 3] += affine[:3, 2] * item.index
                name = item.sample_id
                for channel_index, volume in enumerate(volumes):
                    plane, _ = extract_slice(volume.volume, item, affine=affine)
                    _write_scalar(images / f"{name}_{channel_index:04d}.nii.gz",
                                  plane[None], slice_affine)
                _, target_plane = extract_slice(volumes[0].volume, item, affine=affine,
                                                segmentation=remapped, target_affine=mask.affine)
                from types import SimpleNamespace
                _write_nifti(labels / f"{name}.nii.gz", target_plane[None],
                             SimpleNamespace(affine=slice_affine))
                if partition == "train":
                    for label_index, label_name in enumerate(recipe.labels, 1):
                        positives[label_name] += int(np.count_nonzero(target_plane == label_index))
                mapping[partition].append(name)
                mapping["case_samples"][record.case_id].append(dict(
                    sample_id=name, field_id=field_id, axis=item.axis, index=item.index,
                    source_case_id=record.case_id, geometry_sha256=item.geometry_sha256))
            if not mapping["case_samples"][record.case_id]:
                raise ValueError(f"{detail['case_name']}: no valid selected slices in configured fields")
        if not mapping["train"] or not mapping["validation"]:
            raise ValueError("Selected slices need training and validation source cases")
        if any(value == 0 for value in positives.values()):
            raise ValueError("Every configured label needs a positive selected training slice")
        if ignore_seen:
            mapping["ignore_label"] = True
        return mapping

    def _existing_workspace(self, output, settings, preprocessing_sha):
        manifest_path = output / "piriview_train_input.json"
        if (
            output.is_symlink()
            or not manifest_path.is_file()
            or manifest_path.stat().st_size > 1024 * 1024
        ):
            raise FileExistsError(
                "TRAIN output exists but is not this pipeline's owned workspace"
            )
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("preprocessing_sha256") != preprocessing_sha:
            raise FileExistsError(
                "TRAIN output belongs to different Dataset or preprocessing settings"
            )
        folder = _safe_folder_name(settings)
        if manifest.get("dataset_folder") != folder:
            raise ValueError("TRAIN workspace Dataset identity is inconsistent")
        expected_files = manifest.get("raw_files")
        actual_files = {
            path.relative_to(output / "nnUNet_raw").as_posix(): path
            for path in (output / "nnUNet_raw" / folder).rglob("*")
            if path.is_file()
        }
        if (
            not isinstance(expected_files, dict)
            or set(expected_files) != set(actual_files)
            or any(
                path.is_symlink() or _sha(path) != expected_files[name]
                for name, path in actual_files.items()
            )
        ):
            raise ValueError(
                "Owned nnU-Net raw input changed; choose a new TRAIN output"
            )
        case_mapping = manifest["case_mapping"]
        return NNUNetWorkspace(
            output,
            output / "nnUNet_raw",
            output / "nnUNet_preprocessed",
            output / "nnUNet_results",
            folder,
            tuple(case_mapping["train"]),
            tuple(case_mapping["validation"]),
            output / "nnunet.log",
        )

    @staticmethod
    def preprocessing_fingerprint(dataset, pipeline, backend_version):
        binding, recipe, settings = read_single_model_pipeline(pipeline)
        # Case roles, seed, folds, device, batch, trainer and output are not resampling identity.
        selected = sorted(
            (c.case_id, c.segmentation_id, c.label_sources)
            for c in binding.cases
            if c.partition in {"train", "validation"}
        )
        return _preprocessing_digest(
            dataset.snapshot.content_sha256, dataset.manifest_sha256,
            backend_version, tuple(selected),
            (recipe.channels, recipe.labels, recipe.dimensionality, recipe.normalization),
            settings.configuration,
            settings.plans_identifier, settings.preprocessing_revision,
            settings.dataset_number, settings.dataset_name,
            settings.representation_mode, settings.slice_field_ids,
        )

    @staticmethod
    def _with_assignments(workspace, binding):
        manifest = json.loads((workspace.root / "piriview_train_input.json").read_text(encoding="utf-8"))
        samples = manifest["case_mapping"].get("case_samples")
        if samples is not None:
            return replace(workspace, shared_cache=True,
                train_cases=tuple(v["sample_id"] for c in binding.cases if c.partition == "train" for v in samples.get(c.case_id, ())),
                validation_cases=tuple(v["sample_id"] for c in binding.cases if c.partition == "validation" for v in samples.get(c.case_id, ())))
        return replace(
            workspace,
            shared_cache=True,
            train_cases=tuple(
                f"pv_{i:04d}"
                for i, c in enumerate(binding.cases, 1)
                if c.partition == "train"
            ),
            validation_cases=tuple(
                f"pv_{i:04d}"
                for i, c in enumerate(binding.cases, 1)
                if c.partition == "validation"
            ),
        )

    @staticmethod
    def _preprocessed_files(root):
        files = {}
        for p in sorted(root.rglob("*")):
            if p.is_symlink():
                raise ValueError("Preprocessing outputs cannot use symbolic links")
            if (
                p.is_file()
                and p.name != "splits_final.json"
                and not p.name.startswith(("PiriViewBatch", "PiriViewEpochs"))
            ):
                files[p.relative_to(root).as_posix()] = _sha(p)
        return files

    def _require_image_representation(self, workspace, settings):
        root = workspace.preprocessed / workspace.dataset_folder
        plans = self._read_plans(root / f"{settings.plans_identifier}.json")
        identifier = plans["configurations"][settings.configuration].get(
            "data_identifier"
        )
        if (
            not isinstance(identifier, str)
            or not identifier
            or PurePosixPath(identifier).name != identifier
            or "\\" in identifier
        ):
            raise ValueError("Preprocessed plans have no safe image representation")
        images = root / identifier
        if images.is_symlink() or any(
            not any(
                (images / (case + suffix)).is_file()
                and not (images / (case + suffix)).is_symlink()
                for suffix in (".npz", ".npy", ".b2nd")
            )
            for case in (*workspace.train_cases, *workspace.validation_cases)
        ):
            raise ValueError("Preprocessed image representation is incomplete")

    def preprocessing_status(self, dataset, pipeline, backend_version):
        binding, _, settings = self.validate(dataset, pipeline)
        if settings.preprocessing_source:
            settings = replace(settings, output_directory=settings.preprocessing_source)
        if not settings.preprocessing_directory:
            # Existing owned TRAIN-02A output remains usable without migration/copy.
            root = Path(settings.output_directory)
            path = root / "piriview_train_input.json"
            if not path.is_file():
                return False, "Not preprocessed", None
            _, recipe, _ = read_single_model_pipeline(pipeline)
            sha = sha256(
                canonical_json(
                    {
                        "dataset": self._binding_identity(binding),
                        "recipe": recipe.to_dict(),
                        "dataset_number": settings.dataset_number,
                        "dataset_name": settings.dataset_name,
                        "configuration": settings.configuration,
                        "plans_identifier": settings.plans_identifier,
                        **({"representation_mode": settings.representation_mode,
                            "slice_field_ids": settings.slice_field_ids}
                           if settings.representation_mode != "whole_volume" else {}),
                    }
                )
            ).hexdigest()
            manifest = json.loads(path.read_text())
            if manifest.get("preprocessing_sha256") != sha:
                return False, "Preprocessing identity changed", root
            workspace = NNUNetWorkspace(
                root,
                root / "nnUNet_raw",
                root / "nnUNet_preprocessed",
                root / "nnUNet_results",
                _safe_folder_name(settings),
                (),
                (),
                root / "nnunet.log",
            )
        else:
            fingerprint = self.preprocessing_fingerprint(
                dataset, pipeline, backend_version
            )
            root = Path(settings.preprocessing_directory) / fingerprint
            if not root.exists():
                return False, "Not preprocessed", root
            manifest_path = root / "piriview_train_input.json"
            if (
                not manifest_path.is_file()
                or manifest_path.is_symlink()
                or manifest_path.stat().st_size > 1024**2
            ):
                return False, "Preprocessing incomplete", root
            manifest = json.loads(manifest_path.read_text())
            if manifest.get("preprocessing_sha256") != fingerprint:
                return False, "Preprocessing identity changed", root
            workspace = self._with_assignments(
                NNUNetWorkspace(
                    root,
                    root / "nnUNet_raw",
                    root / "nnUNet_preprocessed",
                    root / "nnUNet_results",
                    _safe_folder_name(settings),
                    (),
                    (),
                    root / "nnunet.log",
                ),
                binding,
            )
        try:
            self.require_preprocessed(workspace, settings, verify_data=False)
        except (ValueError, OSError):
            return False, "Preprocessing incomplete or changed", root
        return True, "✓ Preprocessed — ready to reuse", root

    def training_workspace(self, shared, settings, binding):
        """Private splits/plans/results/logs; hard-link immutable bulk image data.

        Cache and default outputs share a volume. Cross-volume Advanced outputs fail
        with guidance rather than silently copying gigabytes or modifying the cache.
        """
        root = Path(settings.output_directory) / "representations" / shared.root.name
        if root.is_symlink() or any(p.is_symlink() for p in root.parents):
            raise ValueError("Experiment output cannot use symbolic links")
        identity = {"schema_version": 1, "preprocessing_root": str(shared.root)}
        marker = root / "piriview_representation.json"
        if root.exists():
            if (
                not marker.is_file()
                or marker.is_symlink()
                or json.loads(marker.read_text()) != identity
            ):
                raise ValueError(
                    "Experiment output belongs to a different representation; choose a new output"
                )
        else:
            root.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(
                prefix=".piriview-representation-", dir=root.parent
            ) as tmp:
                staging = Path(tmp)
                source_root = shared.preprocessed / shared.dataset_folder
                dest_root = staging / "nnUNet_preprocessed" / shared.dataset_folder
                for source in source_root.rglob("*"):
                    if source.is_symlink():
                        raise ValueError("Unsafe shared preprocessing")
                    target = dest_root / source.relative_to(source_root)
                    if source.is_dir():
                        target.mkdir(parents=True, exist_ok=True)
                    elif (
                        source.name != "splits_final.json"
                        and not source.name.startswith(
                            ("PiriViewBatch", "PiriViewEpochs")
                        )
                    ):
                        target.parent.mkdir(parents=True, exist_ok=True)
                        if source.suffix == ".json":
                            shutil.copyfile(source, target)
                        else:
                            try:
                                os.link(source, target)
                            except OSError as error:
                                raise ValueError(
                                    "Keep experiment outputs on the preprocessing-cache volume for shared image data"
                                ) from error
                (staging / "nnUNet_results").mkdir()
                (staging / "piriview_representation.json").write_text(
                    json.dumps(identity)
                )
                if root.exists():
                    raise FileExistsError("Experiment output appeared during staging")
                os.rename(staging, root)
        for source in (shared.preprocessed / shared.dataset_folder).rglob("*"):
            if (
                not source.is_file()
                or source.name == "splits_final.json"
                or source.name.startswith(("PiriViewBatch", "PiriViewEpochs"))
            ):
                continue
            target = (
                root
                / "nnUNet_preprocessed"
                / shared.dataset_folder
                / source.relative_to(shared.preprocessed / shared.dataset_folder)
            )
            if (
                target.is_symlink()
                or not target.is_file()
                or _sha(target) != _sha(source)
            ):
                raise ValueError(
                    "Experiment training representation changed; choose a new output"
                )
        return replace(
            shared,
            root=root,
            preprocessed=root / "nnUNet_preprocessed",
            results=root / "nnUNet_results",
            log_path=root / "nnunet.log",
            shared_cache=False,
        )

    def environment(self, workspace, settings, seed):
        env = dict(os.environ)
        # Match the unmasked diagnostic worker GPU ordinal space.
        env.pop("CUDA_DEVICE_ORDER", None)
        env.update(
            nnUNet_raw=str(workspace.raw),
            nnUNet_preprocessed=str(workspace.preprocessed),
            nnUNet_results=str(workspace.results),
            PYTHONNOUSERSITE="1",
            PYTHONHASHSEED=str(seed),
            PYTHONUNBUFFERED="1",
        )
        if settings.device.startswith("cuda:"):
            env["CUDA_VISIBLE_DEVICES"] = settings.device.split(":", 1)[1]
        else:
            env.pop("CUDA_VISIBLE_DEVICES", None)
        return env

    def preprocess_command(self, executable, settings):
        return [
            str(executable),
            "-d",
            str(settings.dataset_number),
            "-c",
            settings.configuration,
            "--verify_dataset_integrity",
        ]

    def training_command(self, executable, settings, *, plans_identifier=None):
        if settings.device == "automatic":
            raise ValueError(
                "The engine must resolve Automatic before constructing a training command"
            )
        device = "cuda" if settings.device.startswith("cuda:") else "cpu"
        return [
            str(executable),
            str(settings.dataset_number),
            settings.configuration,
            str(settings.fold),
            "-tr",
            settings.trainer,
            "-p",
            plans_identifier or settings.plans_identifier,
            "-device",
            device,
        ]

    def planned_batch_size(self, settings):
        path = (
            Path(settings.output_directory)
            / "nnUNet_preprocessed"
            / _safe_folder_name(settings)
            / f"{settings.plans_identifier}.json"
        )
        try:
            value = self._read_plans(path)["configurations"][settings.configuration][
                "batch_size"
            ]
            return value if type(value) is int and value > 0 else None
        except (OSError, ValueError, KeyError, TypeError):
            return None

    @staticmethod
    def _read_plans(path):
        if path.is_symlink() or path.stat().st_size > 2 * 1024 * 1024:
            raise ValueError("Unsafe nnU-Net plans file")
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise ValueError("Invalid nnU-Net plans")
        return value

    def prepare_training_plan(self, workspace, settings):
        """Derive a training-only plan; the verified preprocessing plan stays intact."""
        if settings.batch_size is None and settings.epochs is None:
            return settings.plans_identifier
        source = (
            workspace.preprocessed
            / workspace.dataset_folder
            / f"{settings.plans_identifier}.json"
        )
        plans = self._read_plans(source)
        configuration = plans.get("configurations", {}).get(settings.configuration)
        if (
            not isinstance(configuration, dict)
            or type(configuration.get("batch_size")) is not int
            or configuration["batch_size"] < 1
            or not isinstance(configuration.get("data_identifier"), str)
        ):
            raise ValueError(
                "nnU-Net plans do not contain the training batch/data configuration"
            )
        identifier = (
            f"PiriViewBatch{settings.batch_size}"
            if settings.batch_size is not None
            else "PiriView"
        )
        if settings.epochs is not None:
            identifier += f"Epochs{settings.epochs}"
        original_batch_size = configuration["batch_size"]
        plans["plans_name"] = identifier
        if settings.batch_size is not None:
            configuration["batch_size"] = settings.batch_size
        payload = canonical_json(plans)
        target = source.with_name(identifier + ".json")
        record = target.with_suffix(".piriview.json")
        evidence = canonical_json(
            {
                "schema_version": 1,
                "source_plans_identifier": settings.plans_identifier,
                "source_plans_sha256": _sha(source),
                "effective_plans_identifier": identifier,
                "effective_plans_sha256": sha256(payload).hexdigest(),
                "configuration": settings.configuration,
                "planned_batch_size": original_batch_size,
                "batch_size": settings.batch_size,
                **({"epochs": settings.epochs} if settings.epochs is not None else {}),
            }
        )
        # Reuse only the exact previously recorded derived plan, never silently
        # overwrite an external/manual plan or redirect another run's model folder.
        if (
            target.exists()
            or record.exists()
            or target.is_symlink()
            or record.is_symlink()
        ):
            if (
                target.is_symlink()
                or record.is_symlink()
                or not target.is_file()
                or not record.is_file()
                or target.stat().st_size != len(payload)
                or record.stat().st_size != len(evidence)
                or target.read_bytes() != payload
                or record.read_bytes() != evidence
            ):
                raise ValueError(
                    "Derived batch-size plan changed; choose a new TRAIN output"
                )
        else:
            # Exclusive creation protects unrelated existing files. A failed
            # publication removes only files created by this operation.
            created = []
            try:
                for path, data in ((target, payload), (record, evidence)):
                    with path.open("xb") as stream:
                        created.append(path)
                        stream.write(data)
            except Exception:
                for path in created:
                    path.unlink()
                raise
        return identifier

    def write_split(self, workspace, settings, binding=None):
        dataset_root = workspace.preprocessed / workspace.dataset_folder
        if not dataset_root.is_dir():
            raise ValueError("Run successful nnU-Net preprocessing before training")
        split = {
            "train": list(workspace.train_cases),
            "val": list(workspace.validation_cases),
        }
        # TRAIN-02A executes one reviewed split. Repeating it only supplies the
        # selected nnU-Net fold namespace; this is not multi-fold orchestration.
        if binding is not None and binding.fold_plan is not None:
            if settings.representation_mode == "selected_slices":
                source_root = workspace.root
                if workspace.shared_cache:
                    marker = json.loads((workspace.root / "piriview_representation.json").read_text(encoding="utf-8"))
                    source_root = Path(marker["preprocessing_root"])
                manifest = json.loads((source_root / "piriview_train_input.json").read_text(encoding="utf-8"))
                names = {case: [v["sample_id"] for v in values] for case, values in manifest["case_mapping"]["case_samples"].items()}
            else:
                names = {c.case_id: [f"pv_{i:04d}"] for i, c in enumerate(binding.cases, 1)}
            splits = [
                {
                    "train": [name for c in f.training for name in names[c]],
                    "val": [name for c in f.validation for name in names[c]],
                }
                for f in binding.fold_plan.folds
            ]
        else:
            splits = [split for _ in range(settings.fold + 1)]
        (dataset_root / "splits_final.json").write_text(
            json.dumps(splits, indent=2), encoding="utf-8"
        )

    def mark_preprocessed(self, workspace, settings):
        dataset_root = workspace.preprocessed / workspace.dataset_folder
        plans = dataset_root / f"{settings.plans_identifier}.json"
        dataset_json = dataset_root / "dataset.json"
        if not plans.is_file() or not dataset_json.is_file():
            raise ValueError(
                "nnU-Net reported success without its plans/dataset outputs"
            )
        manifest = json.loads(
            (workspace.root / "piriview_train_input.json").read_text(encoding="utf-8")
        )
        marker = {
            "schema_version": 1,
            "preprocessing_sha256": manifest["preprocessing_sha256"],
            "plans_sha256": _sha(plans),
            "dataset_json_sha256": _sha(dataset_json),
        }
        if workspace.shared_cache and not settings.preprocessing_source:
            self._require_image_representation(workspace, settings)
            marker["files"] = self._preprocessed_files(dataset_root)
        (workspace.root / "piriview_preprocessed.json").write_text(
            json.dumps(marker, indent=2, sort_keys=True), encoding="utf-8"
        )

    def require_preprocessed(self, workspace, settings, *, verify_data=True):
        marker_path = workspace.root / "piriview_preprocessed.json"
        if (
            marker_path.is_symlink()
            or not marker_path.is_file()
            or marker_path.stat().st_size > 2 * 1024**2
        ):
            raise ValueError("Run successful nnU-Net preprocessing before training")
        marker = json.loads(marker_path.read_text(encoding="utf-8"))
        manifest = json.loads(
            (workspace.root / "piriview_train_input.json").read_text(encoding="utf-8")
        )
        dataset_root = workspace.preprocessed / workspace.dataset_folder
        plans = dataset_root / f"{settings.plans_identifier}.json"
        dataset_json = dataset_root / "dataset.json"
        if not plans.is_file() or not dataset_json.is_file():
            raise ValueError("nnU-Net preprocessed plans/dataset outputs are missing")
        expected = {
            "schema_version": 1,
            "preprocessing_sha256": manifest["preprocessing_sha256"],
            "plans_sha256": _sha(plans),
            "dataset_json_sha256": _sha(dataset_json),
        }
        if workspace.shared_cache and not settings.preprocessing_source:
            self._require_image_representation(workspace, settings)
            files = marker.get("files")
            if (
                not isinstance(files, dict)
                or not files
                or any(
                    not isinstance(p, str)
                    or not p
                    or "\\" in p
                    or PurePosixPath(p).is_absolute()
                    or ".." in PurePosixPath(p).parts
                    for p in files
                )
                or (verify_data and files != self._preprocessed_files(dataset_root))
                or any(
                    not (dataset_root / p).is_file() or (dataset_root / p).is_symlink()
                    for p in files
                )
            ):
                raise ValueError(
                    "Preprocessed image files changed or are missing; reprocess into a new cache"
                )
            expected["files"] = files
        if marker != expected:
            raise ValueError(
                "nnU-Net preprocessing identity changed; run into a new TRAIN output"
            )


def worker_request(
    path, operation, argv, *, epochs=None, resume_checkpoint=None, ownership=None,
    augmentation=None, representation=None
):
    Path(path).write_text(
        json.dumps(
            {
                "protocol": 1,
                "operation": operation,
                "argv": list(argv),
                **({"augmentation": augmentation} if augmentation is not None else {}),
                **({"representation": representation} if representation is not None else {}),
                **({"epochs": epochs} if epochs is not None else {}),
                **(
                    {"resume_checkpoint": str(resume_checkpoint)}
                    if resume_checkpoint is not None
                    else {}
                ),
                **({"ownership": ownership} if ownership is not None else {}),
            },
            sort_keys=True,
        ),
        encoding="utf-8",
    )


@lru_cache(maxsize=64)
def _preprocessing_digest(content, manifest, backend_version, selected, recipe,
                          configuration, plans, revision, dataset_number, dataset_name,
                          representation_mode="whole_volume", slice_field_ids=()):
    """Pure bounded digest cache; augmentation/roles/device are not dependencies.

    This caches no paths or file readiness. Immutable recipe/selections and exact
    portable content/manifest/version fully determine the unchanged wire digest.
    """
    value = dict(
                schema_version=2,
                engine="local_nnunet",
                backend="nnunet.v2",
                backend_version=backend_version,
                content=content,
                manifest=manifest,
                selections=selected,
                recipe=dict(
                    channels=list(recipe[0]),
                    labels=list(recipe[1]),
                    dimensionality=recipe[2],
                    normalization=recipe[3],
                ),
                configuration=configuration,
                plans=plans,
                revision=revision,
                dataset_number=dataset_number,
                dataset_name=dataset_name,
            )
    if representation_mode != "whole_volume":
        value["representation_mode"] = representation_mode
        value["slice_field_ids"] = list(slice_field_ids)
    return sha256(canonical_json(value)).hexdigest()
