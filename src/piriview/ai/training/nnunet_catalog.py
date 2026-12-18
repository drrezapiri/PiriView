"""Local nnU-Net plan catalog, separate from logical case I/O and Qt state.

nnU-Net 2.8.1 PlansManager uses a shallow parent update for inheritance. Recognize
dependencies without enabling cascade/custom execution. No runtime imports here.
"""
from dataclasses import replace
from pathlib import Path, PurePosixPath
import math
import json

from piriview.ai.training_models import TrainingModelDescriptor, TrainingModelCapability, TaskPortCapability
from piriview.ai.contracts.common import freeze_json
from .pipeline import BACKEND_ID, read_single_model_pipeline, build_single_model_pipeline

SUPPORTED = {
    "3d_fullres": ("nnU-Net 3D Full Resolution", 3, "Volumetric training at the full-resolution plan. Whole-case volume input/output."),
    "2d": ("nnU-Net 2D", 2, "Slice-wise training inside nnU-Net. Logical inputs, outputs and partitions remain whole 3D cases; no slice-index input."),
    "3d_lowres": ("nnU-Net 3D Low Resolution", 3, "Volumetric lower-resolution training for greater spatial context. Final predictions return to the original case grid."),
}
CAPABILITY = TrainingModelCapability((TaskPortCapability("image", 1, 16),), (TaskPortCapability("segmentation", 1, 16),))


def descriptor(engine_id, identifier):
    name, dimensions, description = SUPPORTED.get(identifier, (
        "nnU-Net " + identifier, None, "Configuration advertised by this dataset's plans."))
    return TrainingModelDescriptor(engine_id, "nnunet_" + identifier, name, BACKEND_ID, CAPABILITY,
        1000, identifier, "nnUNetTrainer", description, training_dimensions=dimensions, is_default=identifier == "3d_fullres")


def resolve_configuration(plans, identifier, visited=()):
    configurations = plans.get("configurations")
    if not isinstance(configurations, dict) or not isinstance(configurations.get(identifier), dict):
        raise ValueError("Configuration is missing from nnU-Net plans: " + identifier)
    if identifier in visited or len(visited) >= 32:
        raise ValueError("Circular/oversized nnU-Net configuration inheritance")
    current = dict(configurations[identifier])
    parent = current.get("inherits_from")
    if parent is not None:
        if not isinstance(parent, str):
            raise ValueError("Invalid configuration inheritance")
        base = resolve_configuration(plans, parent, (*visited, identifier))
        base.update(current)
        current = base
    return current


def plan_roots(engine, dataset, pipeline):
    """Exact compatible sibling identities; never a broad workspace scan."""
    from .pipeline import build_single_model_pipeline
    settings = read_single_model_pipeline(pipeline)[2]
    roots = []
    if settings.preprocessing_directory:
        for identifier in dict.fromkeys((settings.configuration, *SUPPORTED)):
            sibling = replace(settings, configuration=identifier, model_id=None,
                              representation_mode=(settings.representation_mode if identifier == "2d" else "whole_volume"),
                              slice_field_ids=(settings.slice_field_ids if identifier == "2d" else ()))
            spec = build_single_model_pipeline(dataset, type_options(dataset, pipeline), sibling)
            root = Path(settings.preprocessing_directory) / engine.backend.preprocessing_fingerprint(dataset, spec, engine.status().version)
            roots.append(root)
    roots += [Path(p) for p in (settings.preprocessing_source, settings.output_directory) if p]
    return tuple(dict.fromkeys(roots))


def type_options(dataset, pipeline):
    from piriview.ai.contracts.preparation import ExperimentOptions
    binding, recipe, settings = read_single_model_pipeline(pipeline)
    return ExperimentOptions(recipe, binding.cases, binding.seed, binding.patient_groups_reviewed,
        settings.output_directory, settings.device, binding.undeclared_references_reviewed, binding.fold_plan)


def catalog(engine, dataset, pipeline):
    from .nnunet import _safe_folder_name
    settings = read_single_model_pipeline(pipeline)[2]
    paths = tuple(root / "nnUNet_preprocessed" / _safe_folder_name(settings) / (settings.plans_identifier + ".json")
                  for root in plan_roots(engine, dataset, pipeline))
    stamps = []
    for path in paths:
        try:
            st = path.stat()
            stamps.append((str(path), st.st_size, st.st_mtime_ns, st.st_ctime_ns))
        except FileNotFoundError:
            stamps.append((str(path), None))
    key = (tuple(stamps), settings.configuration, settings.representation_mode, settings.slice_field_ids)
    def dependencies(rows):
        targets = [p.parents[2] / "piriview_preprocessed.json" for p in paths]
        targets += [p.parents[2] / "piriview_train_input.json" for p in paths]
        targets += [Path(dict(m.plan)["plans_path"]).parent / dict(m.plan)["data_identifier"] for m in rows if m.plan]
        values = []
        for target in targets:
            try:
                info = target.stat()
                values.append((str(target), info.st_size, info.st_mtime_ns, info.st_ctime_ns))
            except FileNotFoundError:
                values.append((str(target), None))
        return tuple(values)
    if key in engine._catalog_cache:
        evidence, saved = engine._catalog_cache[key]
        if evidence == dependencies(saved):
            return saved
    path = next((p for p in paths if p.exists()), None)
    if path is None:
        default = descriptor(engine.descriptor.engine_id, settings.configuration)
        result = (replace(default, state="Planning required", reason="Discover configurations to generate dataset plans before choosing another configuration.",
                          supported=settings.configuration in SUPPORTED),)
    else:
        rows = []
        try:
            manifest_path = path.parents[2] / "piriview_train_input.json"
            if manifest_path.is_symlink() or not manifest_path.is_file() or manifest_path.stat().st_size > 1024**2:
                raise ValueError("Plans have no safe owned dataset binding")
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if (not isinstance(manifest, dict) or manifest.get("dataset_content_sha256") != dataset.snapshot.content_sha256
                    or manifest.get("dataset_manifest_sha256") != dataset.manifest_sha256
                    or manifest.get("dataset_folder") != _safe_folder_name(settings)):
                raise ValueError("Plans belong to a different dataset; configuration availability cannot be inferred")
            plans = engine.backend._read_plans(path)
            configurations = plans.get("configurations")
            if not isinstance(configurations, dict) or not configurations or len(configurations) > 128:
                raise ValueError("Invalid/empty nnU-Net configuration catalog")
            for identifier in configurations:
                item = descriptor(engine.descriptor.engine_id, identifier)
                try:
                    values = resolve_configuration(plans, identifier)
                    dependency = values.get("previous_stage")
                    identifier_data = values.get("data_identifier")
                    if (not isinstance(identifier_data, str) or not identifier_data or "\\" in identifier_data or ":" in identifier_data
                            or PurePosixPath(identifier_data).name != identifier_data or identifier_data in {".", ".."}
                            or type(values.get("batch_size")) is not int or values["batch_size"] < 1):
                        raise ValueError("Invalid batch size or data identifier")
                    dimensions = item.training_dimensions
                    if identifier in SUPPORTED:
                        for name in ("spacing", "patch_size"):
                            if (not isinstance(values.get(name), list) or len(values[name]) != dimensions
                                    or any(type(v) not in (int, float) or not math.isfinite(v) or v <= 0
                                           or name == "patch_size" and type(v) is not int for v in values[name])):
                                raise ValueError("Invalid or missing " + name + " for this configuration")
                    unsupported = identifier not in SUPPORTED or dependency is not None or values.get("inherits_from") is not None
                    reason = ("Cascade execution is deferred; requires previous stage " + str(dependency)
                              if dependency is not None else "This plan configuration requires a separately qualified provider mapping.") if unsupported else ""
                    images = path.parent / identifier_data
                    # Native case IDs stay complete-case bindings, including 2D.
                    binding = read_single_model_pipeline(pipeline)[0]
                    if settings.representation_mode == "selected_slices" and identifier == "2d":
                        manifest_path = path.parents[2] / "piriview_train_input.json"
                        mapping = json.loads(manifest_path.read_text(encoding="utf-8"))["case_mapping"] if manifest_path.is_file() else {}
                        expected = [sample["sample_id"] for values in mapping.get("case_samples", {}).values() for sample in values]
                    else:
                        expected = [f"pv_{i:04d}" for i, c in enumerate(dataset.snapshot.cases, 1)
                                    if c.case_id in {b.case_id for b in binding.cases if b.partition in {"train", "validation"}}]
                    ready = bool(expected) and not images.is_symlink() and all(any((images / (case + suffix)).is_file()
                        and not (images / (case + suffix)).is_symlink() for suffix in (".npz", ".npy", ".b2nd")) for case in expected)
                    # Presence in sibling plans does not satisfy this configuration's verified cache.
                    if ready and identifier in SUPPORTED:
                        sibling = replace(settings, configuration=identifier, model_id=None,
                            representation_mode=settings.representation_mode if identifier == "2d" else "whole_volume",
                            slice_field_ids=settings.slice_field_ids if identifier == "2d" else ())
                        spec = build_single_model_pipeline(dataset, type_options(dataset, pipeline), sibling)
                        ready = engine.backend.preprocessing_status(dataset, spec, engine.status().version)[0]
                    details = freeze_json({"configuration": identifier, "plans_identifier": settings.plans_identifier,
                        "spacing_unit": "mm", "patch_size_unit": "voxels",
                        "plans_name": plans.get("plans_name"), "plans_path": str(path),
                        **{k: values.get(k) for k in ("spacing", "patch_size", "batch_size", "data_identifier", "previous_stage", "inherits_from")}})
                    item = replace(item, supported=not unsupported, state="Unsupported by current PiriView provider" if unsupported else "Ready" if ready else "Preprocessing required",
                                   reason=reason or ("Verified configuration-specific representation is ready." if ready else "Prepare this configuration's representation in Preprocessing."), plan=tuple(details.items()))
                except (ValueError, OSError, KeyError, TypeError) as error:
                    item = replace(item, supported=False, state="Invalid / broken", reason=str(error))
                rows.append(item)
            if settings.configuration not in configurations:
                rows.append(replace(descriptor(engine.descriptor.engine_id, settings.configuration), supported=False,
                    state="Unavailable for this dataset", reason="The saved configuration was not generated in these plans."))
            result = tuple(rows)
        except (ValueError, OSError, TypeError) as error:
            result = (replace(descriptor(engine.descriptor.engine_id, settings.configuration), supported=False,
                              state="Invalid / broken", reason=str(error)),)
    if len(engine._catalog_cache) >= 64:
        engine._catalog_cache.clear()
    engine._catalog_cache[key] = (dependencies(result), result)
    return result
