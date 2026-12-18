"""Local nnU-Net result discovery and deployment for the fixed inference adapter.

No weights are deserialized here. Actual model qualification remains an owned,
explicitly reviewed runtime operation in AI Models.
"""

import json
import math
from pathlib import Path

from piriview.ai.contracts.package import ModelComponent
from piriview.ai.model_candidate import DeploymentBundle, DeploymentStrategy
from .folds import safe_path
from .pipeline import read_single_model_pipeline

STRATEGIES = (
    DeploymentStrategy("all_folds", "All planned folds",
                       1, 20, requires_all=True, recommended=True,
                       description="Requires all planned folds. nnU-Net averages fold prediction logits."),
    DeploymentStrategy("selected_folds", "Selected completed folds · Explicit subset", 1, 20,
                       description="Record an explicit subset; this is not a full planned-fold ensemble."),
    DeploymentStrategy("single_fold", "One selected completed fold",
                       description="Deploy exactly one explicitly selected completed fold."),
)


def read_metadata(path):
    path = safe_path(path)
    if not path.is_file() or path.stat().st_size > 8 * 1024**2:
        raise ValueError(f"Missing or oversized model metadata: {path.name}")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"Invalid model metadata: {path.name}")
    return value


def finite_json(value):
    """nnU-Net may emit NaN for absent labels; preserve that as unavailable."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {k: finite_json(v) for k, v in value.items()}
    if isinstance(value, list):
        return [finite_json(v) for v in value]
    return value


def revision(engine, dataset, pipeline, ownership):
    root, _, model = engine._training_locations(dataset, pipeline)
    files = [root / "fold-owner.json", model.parent / "plans.json",
             model.parent / "dataset.json", model / "validation" / "summary.json"]
    files.append(engine._training_locations(dataset, pipeline)[1] / "piriview_training_runtime.json")
    for name in ("checkpoint_final.pth", "checkpoint_best.pth", "checkpoint_latest.pth"):
        files += [model / name, (model / name).with_suffix(".piriview.json")]
    stamps = []
    for path in files:
        path = safe_path(path)
        try:
            stat = path.stat()
            stamps.append((str(path), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))
        except FileNotFoundError:
            stamps.append((str(path), None))
    return (json.dumps(ownership, sort_keys=True), tuple(stamps))


def inspect(engine, dataset, pipeline, ownership):
    info = engine.inspect_training(dataset, pipeline, ownership)
    _, _, model = engine._training_locations(dataset, pipeline)
    final = str(model / "checkpoint_final.pth")
    result = dict(metrics={}, per_class={}, raw={}, metric_source=None,
                  metric_message="Validation metrics unavailable", artifacts=info["artifacts"],
                  deployable=final in info["completed_artifacts"], model_path=str(model))
    result["reproducibility"] = None
    runtime = engine._training_locations(dataset, pipeline)[1] / "piriview_training_runtime.json"
    if runtime.is_file():
        try:
            data = read_metadata(runtime)
            if data.get("ownership") == ownership:
                result["reproducibility"] = {k: data.get(k) for k in
                    ("engine_id", "engine_version", "runtime_versions", "python_version", "resolved_device", "recorded_at", "augmentation")}
        except (OSError, ValueError):
            pass
    try:
        plans = read_metadata(model.parent / "plans.json")
        metadata = read_metadata(model.parent / "dataset.json")
        _, recipe, settings = read_single_model_pipeline(pipeline)
        expected_labels = {"background": 0, **{name: i for i, name in enumerate(recipe.labels, 1)}}
        if settings.representation_mode == "selected_slices":
            from .nnunet import selected_manifest_path
            source = read_metadata(selected_manifest_path(engine, dataset, pipeline))
            if source["case_mapping"].get("ignore_label"):
                expected_labels["ignore"] = len(recipe.labels) + 1
        if (not isinstance(plans.get("configurations", {}).get(settings.configuration), dict) or
                len(metadata.get("channel_names", {})) != len(recipe.channels) or
                metadata.get("labels") != expected_labels):
            raise ValueError("Model metadata is incompatible with this experiment")
    except (OSError, ValueError, TypeError) as error:
        result["deployable"] = False
        result["deployment_message"] = str(error)
    summary = model / "validation" / "summary.json"
    # A final checkpoint alone is not a successful run. Generic Results also checks
    # the execution record is Completed before aggregating or offering deployment.
    if not result["deployable"] or not summary.is_file():
        return result
    try:
        raw = read_metadata(summary)
        binding = read_single_model_pipeline(pipeline)[0]
        settings = read_single_model_pipeline(pipeline)[2]
        validation = {c.case_id for c in binding.cases if c.partition == "validation"}
        if settings.representation_mode == "selected_slices":
            from .nnunet import selected_manifest_path
            manifest = read_metadata(selected_manifest_path(engine, dataset, pipeline))
            expected = {sample["sample_id"] + ".nii.gz" for case in validation
                        for sample in manifest["case_mapping"]["case_samples"][case]}
            result["sample_provenance"] = {sample["sample_id"]: sample
                for case in validation for sample in manifest["case_mapping"]["case_samples"][case]}
            result["metric_unit"] = "selected_2d_sample"
        else:
            expected = {f"pv_{i:04d}.nii.gz" for i, c in enumerate(dataset.snapshot.cases, 1)
                        if c.case_id in validation}
        per_case = raw.get("metric_per_case")
        if not isinstance(per_case, list) or not per_case:
            raise ValueError("Validation summary has no per-case evidence")
        names = [str(c.get("reference_file", "")).replace("\\", "/").rsplit("/", 1)[-1]
                 for c in per_case if isinstance(c, dict)]
        if set(names) != expected or len(names) != len(expected):
            raise ValueError("Validation summary does not match this fold's saved validation cases")
        foreground = raw.get("foreground_mean", {})
        if not isinstance(foreground, dict) or not isinstance(raw.get("mean"), dict):
            raise ValueError("Invalid validation metric structure")
        metrics = {name: float(value) for name in ("Dice", "IoU")
                   if type(value := foreground.get(name)) in (int, float)
                   and math.isfinite(value) and 0 <= value <= 1}
        result.update(metrics=metrics, per_class=finite_json(raw["mean"]),
                      raw=finite_json(raw), metric_source=str(summary),
                      metric_message="Available" if metrics else "Metrics are undefined for these labels")
    except (OSError, ValueError, TypeError) as error:
        result["metric_message"] = str(error)
    return result


def bundle(engine, dataset, folds, strategy, selected):
    from .local_engine import _file_sha256
    from piriview.ai.execution.preflight import component_problems, metadata_problems

    choice = next((s for s in STRATEGIES if s.strategy_id == strategy), None)
    if choice is None:
        raise ValueError("Unsupported nnU-Net deployment strategy")
    choice.validate(selected, [f.record["fold"] for f in folds if f.record["state"] == "completed"], len(folds))
    selected = sorted(selected)
    fold = selected[0]
    context = next(f for f in folds if f.record["fold"] == fold)
    if context.record["state"] != "completed":
        raise ValueError("Selected fold is not Completed")
    info = inspect(engine, dataset, context.pipeline, context.ownership)
    if not info["deployable"]:
        raise ValueError(info.get("deployment_message") or "The selected fold's final checkpoint is missing or no longer verified.")
    model = Path(info["model_path"])
    plans, metadata = read_metadata(model.parent / "plans.json"), read_metadata(model.parent / "dataset.json")
    settings = read_single_model_pipeline(context.pipeline)[2]
    selected_slices = settings.representation_mode == "selected_slices"
    sample_provenance = {}
    if selected_slices:
        from .nnunet import selected_manifest_path
        from .selected_slices import VERSION
        manifest = read_metadata(selected_manifest_path(engine, dataset, context.pipeline))
        groups = manifest["case_mapping"]
        axes = {sample["axis"] for values in groups["case_samples"].values() for sample in values}
        if axes != {"axial"}:
            raise ValueError("Selected sample manifest has an unsupported or mixed axis")
        sample_provenance = dict(training_samples=len(groups["train"]),
                                 validation_samples=len(groups["validation"]),
                                 selected_axis="axial", parser_extractor=VERSION,
                                 representation_sha256=manifest["preprocessing_sha256"])
        field_names = {"field:" + field["field_id"]: field["name"]
                       for detail in dataset.snapshot.metadata["cases"]
                       for field in detail.get("case_fields", ())}
    sources = {"plans": model.parent / "plans.json", "dataset": model.parent / "dataset.json"}
    roles = {"plans": "plans", "dataset": "dataset_metadata"}
    paths = {"plans": "plans.json", "dataset": "dataset.json"}
    for fold_id in selected:
        binding = next(f for f in folds if f.record["fold"] == fold_id)
        result = inspect(engine, dataset, binding.pipeline, binding.ownership)
        if not result["deployable"]:
            raise ValueError("Selected fold is missing a verified final checkpoint")
        folder = Path(result["model_path"])
        if (read_metadata(folder.parent / "plans.json") != plans or
                read_metadata(folder.parent / "dataset.json") != metadata or
                read_single_model_pipeline(binding.pipeline)[2].configuration != settings.configuration):
            raise ValueError("Selected folds have incompatible training plans or Dataset metadata")
        key = "checkpoint" if len(selected) == 1 else f"checkpoint-{fold_id}"
        sources[key] = folder / "checkpoint_final.pth"
        roles[key] = "checkpoint"
        paths[key] = f"fold_{fold_id}/checkpoint_final.pth"
    artifacts = [dict(artifact_id=key, role=roles[key], path=paths[key],
                      size_bytes=safe_path(path).stat().st_size, sha256=_file_sha256(path))
                 for key, path in sources.items()]
    component = ModelComponent.from_dict(dict(
        component_id="model", task="segmentation",
        inputs=[dict(name="image", kind="image", required=True, spatial_dimensions=2 if selected_slices else 3,
                     channels=[dict(name=name, quantity="intensity", unit="unspecified")
                               for _, name in sorted(metadata["channel_names"].items(), key=lambda x: int(x[0]))])],
        outputs=[p.to_dict() for p in engine.output_signature(dataset, context.pipeline)],
        adapter=dict(id="nnunet.v2", api_version=1, framework="nnunetv2",
                     qualified_runtime_profile="local_nnunet", dataset_id=str(settings.dataset_number),
                     configuration=settings.configuration, folds=[str(f) for f in selected],
                     checkpoint_name="checkpoint_final.pth", test_time_augmentation=False,
                     preprocessing_owner="adapter",
                     **({"representation_mode": "selected_slices", "slice_metadata_schema": "piriview.slice_metadata.v1"}
                        if selected_slices else {})), artifacts=artifacts,
        capabilities={name: dict(status="supported" if name == "infer" else "undocumented",
                                 reason="PiriView trained artifact" if name == "infer" else "Not declared for deployment")
                      for name in ("infer", "train_from_scratch", "initialize_pretrained", "resume_checkpoint")},
        empty_prediction_policy="valid_empty"), "/components/0")
    problems = (*component_problems(component), *metadata_problems(component, plans, metadata))
    if problems:
        raise ValueError("Model cannot use the current inference adapter: " + "; ".join(problems))
    return DeploymentBundle((component,), sources,
                            dict(strategy=strategy, folds=selected, configuration=settings.configuration,
                                 representation_mode=settings.representation_mode,
                                 **({"training_slice_fields": [field_names.get(field, field) for field in settings.slice_field_ids],
                                     "training_slice_field_ids": list(settings.slice_field_ids),
                                     "deployment_inputs": ["Image3D", "Text:piriview.slice_metadata.v1"],
                                     "network_input": "Image2D", "logical_output": "Segmentation2D",
                                     **sample_provenance}
                                    if selected_slices else {}),
                                 engine_id=engine.descriptor.engine_id,
                                 method=dict(id="nnunet.v2.multifold" if len(selected) > 1 else "nnunet.v2.single_fold",
                                             name="nnU-Net multi-fold ensemble" if len(selected) > 1 else "nnU-Net single-fold inference",
                                             recommended=choice.recommended,
                                             output_policy="final_per_declared_output",
                                             metadata=dict(combination="mean_prediction_logits" if len(selected) > 1 else "single_prediction")),
                                 ensemble="nnunet_mean_logits" if len(selected) > 1 else None,
                                 preprocessing_owner="adapter", test_time_augmentation=False,
                                 preprocessing=dict(plans=plans, dataset_metadata=metadata,
                                     spacing=plans["configurations"][settings.configuration].get("spacing"),
                                     normalization=plans["configurations"][settings.configuration].get("normalization_schemes"),
                                     resampling={k: v for k, v in plans["configurations"][settings.configuration].items() if k.startswith("resampling_")}),
                                 training=dict(architecture=plans["configurations"][settings.configuration].get("architecture"),
                                               standalone_configuration=True, cascade_next_stage_export=False,
                                               trainer=settings.trainer,
                                               effective_batch_size=settings.batch_size or plans["configurations"][settings.configuration].get("batch_size"))))
