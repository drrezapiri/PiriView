"""AI Experiment-owned preparation over independently imported portable inputs.

The legacy frozen-record reader remains available only for explicit migration.
New experiments are configured/reviewed here, never in Batch Workspace.
"""

from hashlib import sha256
from pathlib import Path

from piriview.ai.contracts import TrainingExperiment, decode_record
from piriview.ai.contracts.common import canonical_json, thaw_json
from piriview.ai.contracts.preparation import ExperimentOptions

MAX_EXPERIMENT_BYTES = 16 * 1024**2


def propose_partitions(snapshot, seed):
    """Deterministic patient-group split; proposals require explicit user review."""
    if type(seed) is not int or not 0 <= seed < 2**31:
        raise ValueError("Choose a valid preparation seed")
    from piriview.ai.contracts.folds import generate_fold_plan

    fold = generate_fold_plan(snapshot, k=1, seed=seed).folds[0]
    return {
        case.case_id: "validation" if case.case_id in fold.validation else "train"
        for case in snapshot.cases
    }


def _semantic_digest(values, label_mapping=None):
    """Numeric identity independent of dtype/header, including remapped references."""
    import numpy as np

    digest = sha256(canonical_json(list(values.shape)))
    for plane in values:
        if label_mapping is None:
            chunk = np.array(plane, dtype="<f8", order="C", copy=True)
            if not np.isfinite(chunk).all():
                raise ValueError("Experiment inputs require finite numeric voxels")
            chunk[chunk == 0] = 0
        else:
            chunk = np.zeros(plane.shape, dtype="<u2")
            for source, output in label_mapping.items():
                chunk[plane == source] = output
        digest.update(chunk.tobytes(order="C"))
    return digest.hexdigest()


def validate_preparation(dataset, options, cancel=None):
    """Review exact portable bytes/mapping/partitions without any Batch owner.

    This is input readiness, not nnU-Net/runtime qualification. Kept independently
    callable for the UI and backend so edited/restored JSON cannot bypass safeguards.
    """
    import numpy as np
    from piriview.ai.contracts.dataset import TargetCompleteness, TargetRole
    from piriview.project.serializer import ProjectSerializer
    from piriview.project.service import prepare_workspace
    from piriview.project.sources import SourceResolver
    from .dataset import verify_portable_dataset
    from .state import ExperimentConfiguration

    ExperimentConfiguration(dataset, options)
    if {case.case_id for case in options.cases} != {
        case.case_id for case in dataset.snapshot.cases
    }:
        raise ValueError(
            "Account for every Dataset case, including explicit exclusions"
        )
    if options.recipe.dimensionality != "3d" or options.recipe.augmentation != "none":
        raise ValueError(
            "Current TRAIN supports complete native 3D without PiriView augmentation"
        )
    output = Path(options.output_directory).expanduser()
    if not output.is_absolute() or output.resolve().is_relative_to(dataset.path):
        raise ValueError(
            "Choose an absolute TRAIN output outside the immutable Dataset"
        )
    verify_portable_dataset(dataset, cancel)
    selections = {case.case_id: case for case in options.cases}
    partitions, duplicates = {}, {}
    counts = {"train": 0, "validation": 0}
    positives = {label: 0 for label in options.recipe.labels}
    for record, detail, (checkpoint, overrides) in zip(
        dataset.snapshot.cases, dataset.snapshot.metadata["cases"], dataset.locations
    ):
        if cancel is not None and cancel.is_set():
            raise ValueError("Experiment preparation cancelled")
        selection = selections[record.case_id]
        if selection.partition == "excluded":
            continue
        target = record.targets.get("labels")
        if target is None or target.role is TargetRole.PREDICTION:
            raise ValueError("Predictions cannot be training references")
        if target.completeness not in (
            TargetCompleteness.UNSPECIFIED,
            TargetCompleteness.COMPLETE_POSITIVE,
            TargetCompleteness.COMPLETE_NEGATIVE,
        ):
            raise ValueError(
                "Missing/partial annotations require an explicit exclusion"
            )
        previous = partitions.setdefault(
            record.patient_group_id or record.case_id, selection.partition
        )
        if previous != selection.partition:
            raise ValueError("Related patient studies cannot cross partitions")
        document = ProjectSerializer.load(checkpoint)
        resolver = SourceResolver(document.sources, checkpoint, cancel=cancel)
        for key, path in overrides:
            resolver.locate(key, path)
        prepared = prepare_workspace(document, resolver)
        by_channel = {item["channel_id"]: item for item in detail["inputs"]}
        if not set(options.recipe.channels) <= set(by_channel):
            raise ValueError(f"{detail['case_name']}: a configured channel is missing")
        images = []
        for name in options.recipe.channels:
            key = by_channel[name]["dataset_id"]
            image = prepared.imaging.loaded_dataset(
                key
            ) or prepared.imaging.load_series(key)
            # Reuse image geometry, not Viewer state or a Batch checkpoint owner.
            geometry = image.mpr_geometry
            if geometry is None:
                raise ValueError("TRAIN requires regular scalar image geometry")
            affine = np.eye(4)
            affine[:3, :3] = np.column_stack(
                (geometry.column_step, geometry.row_step, geometry.slice_step)
            )
            affine[:3, 3] = geometry.origin
            images.append((image, affine))
        from .targets import selected_target_mask

        mask = selected_target_mask(
            document,
            selection,
            options.recipe.labels,
            allow_subset=options.fold_plan is not None,
        )
        if mask is None or any(
            tuple(image.shape) != tuple(mask.values.shape)
            or not np.allclose(affine, mask.affine, atol=1e-5, rtol=0)
            for image, affine in images
        ):
            raise ValueError(
                f"{detail['case_name']}: channels and reference must share a native grid"
            )
        ai_origin = mask.prediction_provenance is not None or any(
            label.origin == "ai_prediction" for label in mask.labels
        )
        if ai_origin and target.role is not TargetRole.REVIEWED_CORRECTION:
            raise ValueError(
                "AI-origin references must be explicitly reviewed corrections"
            )
        names = {label.name: label.value for label in mask.labels}
        if not set(options.recipe.labels) <= set(names):
            raise ValueError(f"{detail['case_name']}: a configured label is missing")
        mapping = {names[name]: i for i, name in enumerate(options.recipe.labels, 1)}
        values = {int(value) for value in np.unique(mask.values)}
        if values - {0, *mapping} and options.fold_plan is None:
            raise ValueError("Unmapped labels cannot silently become background")
        foreground = bool(values - {0})
        if (
            not selection.label_sources
            and target.completeness is not TargetCompleteness.UNSPECIFIED
            and foreground
            != (target.completeness is TargetCompleteness.COMPLETE_POSITIVE)
        ):
            raise ValueError(
                "Declared annotation completeness differs from reference voxels"
            )
        keys = [("image", _semantic_digest(image.volume)) for image, _ in images]
        if foreground:
            keys.append(("annotation", _semantic_digest(mask.values, mapping)))
        for key in keys:
            membership = (
                selection.partition
                if options.fold_plan is None
                else tuple(
                    record.case_id in f.validation for f in options.fold_plan.folds
                )
            )
            previous = duplicates.setdefault(key, membership)
            if previous != membership:
                raise ValueError(
                    "Duplicate decoded images or non-empty references cross partitions"
                )
        if selection.partition in counts:
            counts[selection.partition] += 1
        if selection.partition == "train":
            for name in positives:
                positives[name] += int(np.count_nonzero(mask.values == names[name]))
    if not all(counts.values()):
        raise ValueError("Select at least one training and one validation case")
    if not all(positives.values()):
        raise ValueError("Every foreground label needs a positive training example")
    verify_portable_dataset(dataset, cancel)
    return options


def _fingerprint(value):
    return sha256(canonical_json(value)).hexdigest()


def import_experiment_preparation(path, dataset):
    """Read configuration only after binding it to the exact imported snapshot.

    Full Batch publication review remains the authoring responsibility of Batch
    Workspace. Execution independently re-verifies portable bytes and geometry.
    """
    if dataset is None:
        raise ValueError("Import the portable Dataset before its preparation record")
    source = Path(path).expanduser()
    if (
        source.is_symlink()
        or not source.is_file()
        or source.stat().st_size > MAX_EXPERIMENT_BYTES
    ):
        raise ValueError("Choose a valid published .piriexperiment.json file")
    experiment = decode_record(source.read_bytes())
    if not isinstance(experiment, TrainingExperiment):
        raise TypeError("Choose a published PiriView training experiment")
    parameters = experiment.parameters
    if parameters.get("schema_version") != 1:
        raise ValueError("Unsupported experiment preparation version")
    snapshot = dataset.snapshot
    if (
        experiment.dataset_sha256 != _fingerprint(snapshot.to_dict())
        or parameters.get("dataset_content_sha256") != snapshot.content_sha256
    ):
        raise ValueError("Preparation belongs to a different Dataset version")
    options = ExperimentOptions.from_dict(thaw_json(parameters["options"]))
    # Reuse the shared root validator for exact case/segmentation membership.
    from .state import ExperimentConfiguration

    ExperimentConfiguration(dataset, options)
    return options
