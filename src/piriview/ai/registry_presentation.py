"""Read-only registry presentation shared by candidates and installed models.

Storage, typed signatures and provider deployment definitions remain authoritative.
These functions format values only; they never infer clinical or engine behavior.
"""

from collections.abc import Mapping

from piriview.ai.contracts.common import thaw_json


SECTION_TITLES = {
    "identity": "Identity",
    "training_population": "Training population",
    "dataset": "Dataset provenance",
    "task_io": "Task and typed I/O",
    "engine": "Engine / backend",
    "preprocessing": "Preprocessing",
    "training": "Training",
    "validation": "Validation",
    "deployment": "Deployment",
    "postprocessing": "Postprocessing",
    "artifacts": "Artifacts / checksums",
    "software": "Software / reproducibility",
}
LABELS = {
    "engine_id": "Engine ID",
    "backend_id": "Backend",
    "display_name": "Name",
    "model_id": "Model ID",
    "model_name": "Model",
    "folds": "Folds used",
    "folds_trained": "Folds trained",
    "planned_folds": "Planned folds",
    "effective_batch_size": "Effective batch size",
    "batch_size_mode": "Batch size setting",
    "requested_device_mode": "Requested device",
    "actual_devices": "Recorded devices",
    "epoch": "Last recorded epoch",
    "epochs": "Configured epochs",
    "sd": "SD",
    "sd_ddof": "SD degrees of freedom",
    "total_bytes": "Total size (bytes)",
    "typed_io": "Typed inputs / outputs",
    "sha256": "SHA-256",
    "content_sha256": "Content SHA-256",
    "manifest_sha256": "Manifest SHA-256",
    "configuration_identity": "Configuration fingerprint",
    "representation_mode": "Training representation",
    "training_slice_fields": "Training slice fields",
    "training_samples": "Training samples",
    "validation_samples": "Validation samples",
    "selected_axis": "Selected slice axis",
    "deployment_inputs": "Deployment inputs",
    "network_input": "Network input",
    "logical_output": "Logical output",
    "model_fingerprint": "Model fingerprint",
}
VALUES = {
    "3d_fullres": "3D Full Resolution",
    "2d": "2D",
    "selected_slices": "Selected slices from case fields",
    "whole_volume": "Whole volume — slice-wise",
    "3d_lowres": "3D Low Resolution",
    "kfold": "K-fold cross-validation",
    "single_split": "Single Training / Validation split",
    "custom": "Custom Training / Validation partitions",
    "automatic": "Automatic",
    "auto": "Automatic",
    "override": "Override",
    "equal_fold": "Equal fold weighting",
    "piriview_trained": "PiriView-trained",
    "whole_input": "Whole input",
    "valid_empty": "Empty segmentation allowed",
    "final_per_declared_output": "One final prediction per declared output",
    "all_folds": "All planned folds",
    "selected_folds": "User-selected completed folds",
    "single_fold": "One selected completed fold",
    "adapter": "AI Engine",
}
TECHNICAL_KEYS = {
    "identity",
    "portable_dataset",
    "fold_plan",
    "plans",
    "dataset_metadata",
    "runs",
    "architecture",
    "software_versions",
    "runtime_versions",
    "per_fold_runtime",
    "package_contents",
    "files",
    "sources",
    "path",
    "model_id",
    "engine_id",
    "backend_id",
    "representation",
    "revision",
    "dataset_id",
    "experiment_id",
    "configuration_identity",
    "fingerprint",
    "model_fingerprint",
    "component_id",
    "mapping_version",
    "recipe_id",
    "training_slice_field_ids",
    "parser_extractor",
    "representation_sha256",
}


def label(key):
    return LABELS.get(str(key), str(key).replace("_", " ").capitalize())


def value_text(value):
    if value is None:
        return "Unknown / not recorded"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, float):
        return f"{value:.6g}"
    if isinstance(value, str):
        return VALUES.get(value, value) if value else "Not recorded"
    return str(value)


def readable_rows(value, *, technical=False, prefix=""):
    """Flatten nested evidence into labeled rows, without serialized dictionaries."""
    if isinstance(value, Mapping):
        lines = []
        for key, item in value.items():
            if not technical and key == "augmentation" and isinstance(item, Mapping):
                text = item.get("summary") or item.get("status")
                if text is None:
                    from piriview.ai.training.augmentation import AugmentationConfiguration, summary
                    try:
                        text = summary(AugmentationConfiguration.from_dict(thaw_json(item)))
                    except (TypeError, ValueError):
                        # External/legacy evidence need not use the AUG-07 schema.
                        # Keep its raw evidence available without inventing a recipe.
                        text = "Legacy / not recorded"
                lines.append("Augmentation\n" + str(text))
                continue
            if not technical and (
                key in TECHNICAL_KEYS
                or "sha256" in key
                or key.startswith("resampling_")
            ):
                continue
            name = f"{prefix} / {label(key)}" if prefix else label(key)
            lines.extend(readable_rows(item, technical=technical, prefix=name))
        return lines
    if isinstance(value, (list, tuple)):
        if not value:
            return [f"{prefix}: None recorded"]
        if all(not isinstance(v, (Mapping, list, tuple)) for v in value):
            return [f"{prefix}: {', '.join(value_text(v) for v in value)}"]
        lines = []
        for index, item in enumerate(value, 1):
            name = f"{prefix} / {index}"
            if isinstance(item, Mapping) and "fold" in item:
                name = f"{prefix} / Fold {item['fold']}"
            lines.extend(readable_rows(item, technical=technical, prefix=name))
        return lines
    return [f"{prefix}: {value_text(value)}"]


def port_text(port):
    """Render canonical image/labelmap/category/scalar ports without changing types."""
    kind, name = port.get("kind"), port.get("name", "Unnamed")
    if kind == "image":
        channels = port.get("channels", ())
        names = ", ".join(c.get("name", "Unnamed") for c in channels)
        title = names or name
        if not title.lower().endswith("image"):
            title += " image"
        return f"{title} — {len(channels)} channel{'s' if len(channels) != 1 else ''}"
    if kind in {"labelmap", "segmentation"}:
        names = ", ".join(
            v.get("name", "Unnamed")
            for v in port.get("labels", ())
            if v.get("value") != 0
        )
        return f"{names or name} segmentation"
    if kind in {"category", "categorical", "boolean", "binary"}:
        boolean = (
            kind in {"boolean", "binary"} or port.get("target_definition") == "boolean"
        )
        title = f"{name} — {'boolean' if boolean else 'categorical'} case field"
        classes = port.get("classes", ())
        return title + (f" ({', '.join(classes)})" if classes else "")
    if kind in {"scalar", "continuous"}:
        unit = port.get("unit")
        return f"{name} — scalar case field" + (
            f" ({unit})" if unit and unit != "unspecified" else ""
        )
    return f"{name} — {value_text(kind)}"


def io_rows(metadata):
    typed = metadata.get("typed_io", ())
    if typed:
        lines = []
        assignments = (metadata.get("task") or {}).get("assignments", ())
        image_names = [
            a["variable"]["name"]
            for a in assignments
            if a.get("role") == "input" and a["variable"].get("kind") == "image"
        ]
        for component in typed:
            for direction in ("inputs", "outputs"):
                ports = component.get(direction, ())
                for port in ports:
                    # The experiment's logical input names remain primary even if
                    # the engine uses normalization-prefixed transport channels.
                    if (
                        direction == "inputs"
                        and len(typed) == 1
                        and sum(p.get("kind") == "image" for p in ports) == 1
                        and port.get("kind") == "image"
                        and image_names
                        and len(image_names) == len(port.get("channels", ()))
                    ):
                        port = {
                            **port,
                            "channels": [
                                {**c, "name": n}
                                for c, n in zip(port["channels"], image_names)
                            ],
                        }
                    lines.append(f"{direction.capitalize()}: {port_text(port)}")
                if not component.get(direction):
                    lines.append(f"{direction.capitalize()}: None declared")
        return lines
    # Pre-finalization task data stays visible even when artifacts are unavailable.
    lines = []
    for assignment in (metadata.get("task") or {}).get("assignments", ()):
        role = assignment.get("role")
        variable = assignment.get("variable", {})
        if role not in {"input", "target"}:
            continue
        kind = variable.get("kind")
        desc = variable.get("name", "Unnamed")
        if kind == "case_field":
            desc += f" — {variable.get('value_type') or 'typed'} case field"
        elif kind in {"image", "segmentation"}:
            desc += f" {kind}"
        lines.append(f"{'Inputs' if role == 'input' else 'Outputs'}: {desc}")
    return lines or ["Inputs / outputs: Not recorded"]


def registry_section(metadata, key, *, technical=False):
    data = thaw_json(metadata)
    section = data.get(key, {})
    if technical:
        if key == "task_io":
            section = dict(task=data.get("task"), typed_io=data.get("typed_io"))
        return "\n".join(readable_rows(section, technical=True)) or "Not recorded"
    if key == "task_io":
        lines = io_rows(data)
    elif key == "identity":
        lines = readable_rows(section)
    elif key == "validation":
        lines = [
            f"Completed folds: {section.get('completed', 'Unknown')} / {section.get('planned', 'Unknown')}",
            "Folds evaluated: "
            + (
                ", ".join(
                    str(f["fold"]) for f in section.get("folds", ()) if f.get("metrics")
                )
                or "None with recorded metrics"
            ),
            f"Coverage: {value_text(section.get('coverage'))}",
        ]
        for name, metric in section.get("aggregate", {}).items():
            lines += [
                f"Mean {name}: {value_text(metric.get('mean'))}",
                f"SD {name}: {value_text(metric.get('sd'))} · {metric.get('count', 0)} folds",
            ]
        for fold in section.get("folds", ()):
            metrics = "; ".join(
                f"{n} {value_text(v)}" for n, v in fold.get("metrics", {}).items()
            )
            lines.append(
                f"Fold {fold['fold']}: {value_text(fold.get('state')).capitalize()} · {metrics or fold.get('validation', 'Metrics unavailable')}"
            )
        processed = section.get("postprocessed")
        if processed:
            lines.append("Postprocessing comparison: recomputed raw versus processed, on the same per-fold masks")
            for name, raw in processed.get("raw_aggregate", {}).items():
                post = processed.get("postprocessed_aggregate", {}).get(name, {})
                lines.append(f"{name}: raw {value_text(raw.get('mean'))} → postprocessed {value_text(post.get('mean'))}")
        lines += readable_rows(
            {
                k: v
                for k, v in section.items()
                if k not in {"completed", "planned", "coverage", "aggregate", "folds", "postprocessed"}
            }
        )
    elif key == "postprocessing":
        lines = [f"Status: {section.get('deployment_status', 'None / not configured')}",
                 f"Recipe: {section.get('summary', 'None / not configured')}",
                 f"Evaluation: {section.get('status', 'Not evaluated')}"]
        if (section.get("recipe") or {}).get("operations"):
            lines.append("Connectivity: " + section.get("connectivity", "Not recorded"))
        evaluation = section.get("evaluation")
        if evaluation:
            lines.append("Validation: per-fold comparison; deployment ensemble not independently evaluated")
            for name, raw in evaluation.get("raw_aggregate", {}).items():
                post = evaluation.get("postprocessed_aggregate", {}).get(name, {})
                lines.append(f"{name}: raw {value_text(raw.get('mean'))} → postprocessed {value_text(post.get('mean'))}")
    elif key == "deployment":
        method = section.get("method", {})
        lines = [
            f"Folds used: {', '.join(map(str, section.get('folds', ()))) or 'None selected'}",
            f"Method: {method.get('name') or 'Not recorded; see engine adapter in Details'}",
            f"Selection: {value_text(section.get('strategy'))}",
        ]
        if "recommended" in method:
            lines.append(f"Engine recommendation: {value_text(method['recommended'])}")
        if method.get("output_policy"):
            lines.append(f"Final outputs: {value_text(method['output_policy'])}")
        lines += readable_rows(
            {
                k: v
                for k, v in section.items()
                if k
                not in {
                    "method",
                    "folds",
                    "strategy",
                    "preprocessing",
                    "training",
                    "ensemble",
                    "postprocessing",
                }
            }
        )
    elif key == "preprocessing":
        lines = []
        spacing = section.get("spacing")
        if spacing:
            lines.append(
                "Spacing: " + " × ".join(value_text(v) for v in spacing) + " mm"
            )
        lines += readable_rows({k: v for k, v in section.items() if k != "spacing"})
    elif key == "training":
        visible = dict(section)
        parameters = dict(section.get("parameters", {}))
        parameters.pop("augmentation", None)
        visible["parameters"] = parameters
        if not isinstance(visible.get("augmentation"), Mapping):
            visible["augmentation"] = {"status": "Legacy / not recorded"}
        lines = readable_rows(visible)
        plan = section.get("fold_plan", {})
        lines.append(f"Partition: {value_text(plan.get('strategy'))}")
        for run in section.get("runs", ()):
            lines.append(
                f"Fold {run['fold']}: {value_text(run.get('state')).capitalize()} · Last recorded epoch: {value_text(run.get('epoch'))}"
            )
    elif key == "artifacts":
        lines = [
            f"Files: {len(section.get('files', ()))}",
            f"Total size (bytes): {value_text(section.get('total_bytes'))}",
            "Paths and SHA-256 checksums: Details → Technical Details",
        ]
    else:
        lines = readable_rows(section)
    return "\n".join(lines) or "Unknown / not recorded"


def registry_text(metadata, *, technical=False):
    data = thaw_json(metadata)
    sections = []
    for key, title in SECTION_TITLES.items():
        if not technical and (data.get("registry_inclusion") or {}).get(key) is False:
            continue
        if key in data or key == "task_io":
            sections.append(
                title + "\n" + registry_section(data, key, technical=technical)
            )
    if technical:
        origin = {
            k: data[k]
            for k in (
                "schema_version",
                "source_type",
                "experiment_id",
                "experiment_name",
                "configuration_identity",
            )
            if k in data
        }
        sections.insert(
            0, "Provenance\n" + "\n".join(readable_rows(origin, technical=True))
        )
    return "\n\n".join(sections)
