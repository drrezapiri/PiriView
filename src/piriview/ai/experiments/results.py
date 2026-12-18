"""Experiment results and finalization; registry/runtime remain separate owners."""

import json
import statistics
import hashlib
from collections import Counter
from dataclasses import asdict, replace
from pathlib import Path

from piriview.ai.contracts import ModelPackage, record_digest, decode_record
from piriview.ai.contracts.package import MODEL_REGISTRY_NAMESPACE
from piriview.ai.contracts.common import thaw_json
from piriview.ai.registry.locking import RegistryMutationLock
from piriview.ai.training.folds import atomic_json, experiment_lock_path, safe_path, now
from piriview.ai.training.pipeline import TRAINING_STAGE_ID, read_single_model_pipeline
from piriview.ai.training.augmentation import provenance as augmentation_provenance
from piriview.ai.postprocessing import FEATURE, PostprocessingRecipe, recipe_summary
from .registry_sections import REQUIRED_FIELDS, selection, validate_inclusion, finalized_fields, finalized_metadata

REGISTRY_NAMESPACE = MODEL_REGISTRY_NAMESPACE
USER_FIELDS = (
    "name", "version", "description", "training_population", "intended_population",
    "intended_use", "limitations", "inclusion_exclusion", "authors", "institution", "notes", "license", "source",
    "contact", "intended_setting", "inclusion_criteria", "exclusion_criteria",
)


def model_id(name):
    return "model-" + hashlib.sha256(name.strip().casefold().encode()).hexdigest()[:32]


def registry_package(draft, provenance, components, *, status, lineage):
    missing = [label for key, label in REQUIRED_FIELDS.items() if not draft["fields"][key].strip()]
    if missing:
        raise ValueError("Required to register: " + ", ".join(missing))
    included = selection(draft, provenance)
    fields = finalized_fields(draft, included)
    provenance = finalized_metadata(provenance, included)
    # Stable name identity gives the existing registry an atomic name/version
    # conflict boundary. The manifest digest pins this finalized configuration.
    package_id = model_id(fields["name"])
    payload = dict(format="piriview.ai", schema_version="2.0", kind="package",
                   required_features=[FEATURE] if any(c.postprocessing is not None for c in components) else [],
                   extensions={REGISTRY_NAMESPACE: provenance},
                   package_id=package_id, model_version=fields["version"], display_name=fields["name"],
                   publisher_card=dict(authors=[a.strip() for a in fields["authors"].split(",") if a.strip()],
                                       organization=fields["institution"] or None, license=fields["license"] or None,
                                       references=[fields["source"]] if fields["source"] else [],
                                       status=status,
                                       intended_use=fields["intended_use"],
                                       **{k: fields[k] for k in ("description", "training_population", "intended_population",
                                                                "limitations", "inclusion_exclusion", "notes", "contact",
                                                                "intended_setting", "inclusion_criteria", "exclusion_criteria")}),
                   components=[c.to_dict() for c in components],
                   lineage=lineage)
    return ModelPackage.from_dict(payload)


def validate_registry_semantics(value):
    if (not isinstance(value, dict) or set(value) != {"fields", "registry_inclusion"}
            or not isinstance(value["fields"], dict) or set(value["fields"]) != set(USER_FIELDS)
            or any(not isinstance(v, str) or len(v) > 4096 for v in value["fields"].values())):
        raise ValueError("Invalid registry semantic draft")
    validate_inclusion(value["registry_inclusion"])


def clone_registry_semantics(source_root, target_root):
    """Explicit clone action copies annotations only, never a deployment/weight receipt."""
    source = safe_path(Path(source_root) / "registry-semantic.json")
    if not source.is_file():
        return
    if source.stat().st_size > 128 * 1024:
        raise ValueError("Registry semantic draft is oversized")
    value = json.loads(source.read_text(encoding="utf-8"))
    validate_registry_semantics(value)
    atomic_json(safe_path(Path(target_root) / "registry-semantic.json"), value)


def population_summary(snapshot, case_ids):
    """Summarize recorded structured fields, never infer clinical populations."""
    fields = {}
    for case, detail in zip(snapshot.cases, snapshot.metadata.get("cases", ())):
        if case.case_id not in case_ids:
            continue
        for field in detail.get("case_fields", ()):
            if field.get("kind") not in {"scalar", "number", "integer", "float", "boolean", "bool", "choice", "category", "categorical"}:
                continue
            key = field["field_id"]
            summary = fields.setdefault(key, dict(name=field["name"], kind=field["kind"], unit=field.get("unit"), values=[]))
            if field.get("value") is not None:
                summary["values"].append(field["value"])
    for summary in fields.values():
        values = summary.pop("values")
        summary["recorded_count"] = len(values)
        if summary["kind"] in {"scalar", "number", "integer", "float"}:
            import math
            numbers = [v for v in values if type(v) in (int, float) and math.isfinite(v)]
            summary.update(min=min(numbers) if numbers else None, max=max(numbers) if numbers else None,
                           mean=statistics.mean(numbers) if numbers else None, finite_count=len(numbers))
        else:
            summary["counts"] = dict(Counter(str(v) for v in values))
    return dict(case_count=len(case_ids), case_field_summary=fields,
                per_fold_case_counts=None)


class RegisteredModelReceiptError(RuntimeError):
    """Registration succeeded; only the optional experiment receipt failed."""
    def __init__(self, entry, error):
        self.entry = entry
        super().__init__("The model is registered in AI Models, but its experiment receipt could not be saved: " + str(error))


class SavedModelReceiptError(RuntimeError):
    """Export succeeded; only the optional experiment receipt failed."""
    def __init__(self, path, error):
        self.path = path
        super().__init__(f"The model package is saved to {path}, but its experiment receipt could not be saved: {error}")


def aggregate(folds):
    """Equal fold weighting, population SD; never pool duplicate Custom cases."""
    metrics = {}
    names = sorted({name for r in folds if r["state"] == "completed" for name in r["metrics"]})
    for name in names:
        values = [r["metrics"][name] for r in folds if r["state"] == "completed" and name in r["metrics"]]
        metrics[name] = dict(count=len(values), mean=statistics.mean(values),
                             sd=statistics.pstdev(values), folds=[r["fold"] for r in folds
                             if r["state"] == "completed" and name in r["metrics"]])
    return metrics


class ExperimentResultsService:
    def __init__(self, execution, registry=None):
        self.execution = execution
        self.registry = registry
        self._postprocessing_evaluations = {}
        self._semantic_drafts = {}

    def inspect(self, state):
        context = (self.execution.results_context(state)
                   if self.execution is not None and hasattr(self.execution, "results_context") else None)
        if context is None:
            return None, dict(folds=[], completed=0, planned=0, aggregate={}, coverage="No training configuration")
        semantic_path = context.root.parent.parent / "registry-semantic.json"
        original = getattr(state.selected_experiment, "cloned_from", None)
        if original and str(semantic_path) not in self._semantic_drafts and not semantic_path.exists():
            source = safe_path(state.experiment_output(original) / "registry-semantic.json")
            if source.is_file():
                if source.stat().st_size > 128 * 1024:
                    raise ValueError("Source registry semantic draft is oversized")
                self._semantic_drafts[str(semantic_path)] = json.loads(source.read_text(encoding="utf-8"))
        rows = []
        for binding in context.folds:
            record = binding.record
            try:
                info = context.engine.inspect_fold_result(state.dataset, binding.pipeline, binding.ownership)
            except (OSError, ValueError) as error:
                info = dict(metrics={}, per_class={}, deployable=False, metric_message=str(error))
            completed = record["state"] == "completed" and record["identity"] == context.identity
            rows.append(dict(fold=record["fold"], state=record["state"],
                             metrics=info.get("metrics", {}) if completed else {},
                             per_class=info.get("per_class", {}) if completed else {},
                             model_available=completed and info.get("deployable", False),
                             validation=info.get("metric_message", "Unavailable") if completed else "Not completed",
                             result=info, history=record))
        completed = sum(r["state"] == "completed" for r in rows)
        from piriview.ai.training_models import effective_task
        task = effective_task(state.configuration)
        task_summary = (", ".join(v.name for v in task.selected("input")) + " → " +
                        ", ".join(v.name for v in task.selected("target"))) if task else "Task unavailable"
        stage = state.pipeline.get_stage(TRAINING_STAGE_ID).configuration
        models = context.engine.training_models()
        model = next((m for m in models if m.configuration == stage.parameters.get("configuration") and stage.parameters.get("model_id") in (None, m.model_id)),
                     models[0] if len(models) == 1 else None)
        coverage = ("Standard out-of-fold validation" if context.plan.strategy.value == "kfold"
                    else "Single Training / Validation split" if context.plan.strategy.value == "single_split"
                    else "Custom validation: cases may repeat or never be validated; this is not pooled out-of-fold performance")
        if context.plan.strategy.value == "kfold" and completed < len(rows):
            coverage = "Partial standard out-of-fold validation; some folds are incomplete"
        if stage.parameters.get("representation_mode") == "selected_slices":
            coverage = "Selected 2D slice samples from source-case folds; metrics are not whole-volume validation"
        report = dict(folds=rows, completed=completed, planned=len(rows), aggregate=aggregate(rows),
                      partition_strategy=context.plan.strategy.value, coverage=coverage,
                      task_summary=task_summary, model_name=model.name if model else "Configured model")
        try:
            draft = self.draft(context)
            recipe = PostprocessingRecipe.from_dict(draft.get("postprocessing"))
            report["postprocessing"] = self.postprocessing_report(state, context, recipe, refresh=True)
        except (OSError, ValueError, TypeError) as error:
            # An invalid deployment draft must not hide the original fold results.
            report["postprocessing"] = dict(status="Invalid / unsupported: " + str(error), evaluation=None)
        return context, report

    def draft(self, context):
        path = safe_path(context.root / "candidate.json")
        choices = context.engine.deployment_strategies()
        if not choices:
            raise ValueError("The engine does not provide a deployable model strategy")
        recommended = next((c for c in choices if c.recommended), choices[0])
        strategy, selected = context.engine.recommended_deployment(context.folds)
        value = dict(schema_version=4, identity=context.identity, strategy=strategy or recommended.strategy_id,
                     selected=selected, fields={key: "" for key in USER_FIELDS}, registered=None,
                     created_at=now(), finalized_at=None, saved=None, postprocessing=PostprocessingRecipe().to_dict(), registry_inclusion=None)
        value["fields"].update(name=context.experiment_name, version="1.0.0")
        semantic_path = safe_path(context.root.parent.parent / "registry-semantic.json")
        if not path.exists():
            prior = self._semantic_drafts.get(str(semantic_path))
            if prior is None and semantic_path.is_file():
                if semantic_path.stat().st_size > 128 * 1024:
                    raise ValueError("Registry semantic draft is oversized")
                prior = json.loads(semantic_path.read_text(encoding="utf-8"))
            if prior is not None:
                value["fields"] = dict(prior["fields"])
                value["registry_inclusion"] = prior.get("registry_inclusion")
        if path.exists():
            if path.stat().st_size > 128 * 1024:
                raise ValueError("Registry draft is oversized")
            value = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(value, dict) and value.get("schema_version") == 1:
                value.update(schema_version=2, created_at=now(), finalized_at=None, saved=None)
                if isinstance(value.get("fields"), dict):
                    for key in USER_FIELDS:
                        value["fields"].setdefault(key, "")
            if isinstance(value, dict) and value.get("schema_version") == 2:
                value.update(schema_version=3, postprocessing=PostprocessingRecipe().to_dict())
            if isinstance(value, dict) and value.get("schema_version") == 3:
                value.update(schema_version=4, registry_inclusion=None)
            if (not isinstance(value, dict) or set(value) != {"schema_version", "identity", "strategy", "selected", "fields", "registered", "created_at", "finalized_at", "saved", "postprocessing", "registry_inclusion"}
                    or type(value["schema_version"]) is not int or value["schema_version"] != 4
                    or value["identity"] != context.identity):
                raise ValueError("Registry draft belongs to a different configuration or schema")
            self._validate_draft(value)
        self._validate_draft(value)
        self._semantic_drafts[str(semantic_path)] = {"fields": dict(value["fields"]), "registry_inclusion": value.get("registry_inclusion")}
        return value

    @staticmethod
    def _validate_draft(value):
        PostprocessingRecipe.from_dict(value.get("postprocessing"))
        validate_inclusion(value.get("registry_inclusion"))
        if (not isinstance(value.get("fields"), dict) or set(value["fields"]) != set(USER_FIELDS)
                or any(not isinstance(v, str) or len(v) > 4096 for v in value["fields"].values())
                or not isinstance(value.get("strategy"), str)
                or not isinstance(value.get("selected"), list)
                or any(type(i) is not int or i < 0 for i in value["selected"])
                or len(set(value["selected"])) != len(value["selected"])):
            raise ValueError("Invalid registry draft fields or deployment selection")

    def save_draft(self, context, draft):
        self._validate_draft(draft)
        if draft["identity"] != context.identity:
            raise ValueError("Configuration changed; reopen the candidate form")
        atomic_json(context.root / "candidate.json", draft)
        semantic = dict(fields=draft["fields"], registry_inclusion=draft.get("registry_inclusion"))
        path = safe_path(context.root.parent.parent / "registry-semantic.json")
        atomic_json(path, semantic)
        self._semantic_drafts[str(path)] = semantic

    @staticmethod
    def strategy(context, draft):
        choice = next((c for c in context.engine.deployment_strategies() if c.strategy_id == draft["strategy"]), None)
        if choice is None:
            raise ValueError("The engine does not support this deployment strategy")
        return choice

    def candidate(self, state, context, report, draft):
        choice = self.strategy(context, draft)
        completed = [r["fold"] for r in report["folds"] if r["model_available"]]
        choice.validate(draft["selected"], completed, report["planned"])
        bundle = context.engine.deployment_bundle(state.dataset, context.folds, choice.strategy_id, draft["selected"])
        recipe = PostprocessingRecipe.from_dict(draft.get("postprocessing"))
        if not recipe.operations:
            return bundle
        if len(bundle.components) != 1:
            raise ValueError("This experiment requires an explicit component for postprocessing")
        component = replace(bundle.components[0], postprocessing=recipe)
        return replace(bundle, components=(component,), configuration={**bundle.configuration,
            "postprocessing": dict(recipe=recipe.to_dict(), recipe_sha256=recipe.fingerprint,
                                   position="after_engine_logical_output")})

    def postprocessing_outputs(self, state, context):
        provider = getattr(context.engine, "output_signature", None)
        return () if provider is None else provider(state.dataset, state.pipeline)

    @staticmethod
    def _validation_history(context):
        return record_digest([{k: f.record.get(k) for k in ("fold", "state", "attempt", "started", "ended", "identity")}
                              for f in context.folds if f.record["state"] == "completed"])

    def save_postprocessing(self, state, context, draft, recipe):
        """Commit only deployment settings; never mutate TRAIN configuration/history."""
        recipe.validate_outputs(self.postprocessing_outputs(state, context))
        value = dict(draft, postprocessing=recipe.to_dict(), registered=None, saved=None, finalized_at=None)
        with RegistryMutationLock(experiment_lock_path(state), timeout_seconds=0):
            current_context = self.execution.results_context(state)
            if current_context is None or current_context.identity != context.identity or self.execution.busy():
                raise ValueError("Experiment changed or an AI job is active; reopen postprocessing")
            stored = self.draft(context)
            if stored.get("postprocessing") == recipe.to_dict():
                return stored
            self.save_draft(context, value)
        self._postprocessing_evaluations.clear()
        return value

    def postprocessing_report(self, state, context, recipe, *, refresh=False, verify_hash=False):
        key = (str(context.root), recipe.fingerprint)
        if not refresh and not verify_hash and key in self._postprocessing_evaluations:
            return self._postprocessing_evaluations[key]
        evaluation, message = None, "Needs evaluation" if recipe.active else "None"
        try:
            recipe.validate_outputs(self.postprocessing_outputs(state, context))
        except ValueError as error:
            result = dict(recipe=recipe.to_dict(), recipe_sha256=recipe.fingerprint,
                          status="Invalid / unsupported: " + str(error), evaluation=None)
            self._postprocessing_evaluations[key] = result
            return result
        if recipe.active:
            from piriview.ai.postprocessing_evaluation import current
            try:
                recipe.validate_outputs(self.postprocessing_outputs(state, context))
                path = safe_path(context.root / "postprocessing-evaluation.json")
                if path.is_file():
                    if path.stat().st_size > 8 * 1024**2:
                        raise ValueError("Postprocessing evaluation is oversized")
                    value = json.loads(path.read_text(encoding="utf-8"))
                    pairs = context.engine.validation_prediction_pairs(state.dataset, context.folds)
                    if (value.get("history_sha256") == self._validation_history(context)
                            and current(value, recipe, context.identity, pairs, verify_hash=verify_hash)):
                        evaluation, message = value, "Evaluated"
            except (OSError, ValueError, AttributeError, TypeError):
                message = "Needs evaluation — saved comparison is unavailable, incompatible or stale"
        result = dict(recipe=recipe.to_dict(), recipe_sha256=recipe.fingerprint, status=message, evaluation=evaluation)
        self._postprocessing_evaluations[key] = result
        return result

    def evaluate_postprocessing(self, state, draft, cancel=None):
        from piriview.ai.postprocessing_evaluation import evaluate
        with RegistryMutationLock(experiment_lock_path(state), timeout_seconds=0):
            if self.execution.busy():
                raise ValueError("Wait for the active AI job before evaluation")
            context, report = self.inspect(state)
            if context is None or context.identity != draft["identity"]:
                raise ValueError("Experiment changed; reopen the candidate")
            saved = self.draft(context)
            recipe = PostprocessingRecipe.from_dict(saved["postprocessing"])
            if recipe.to_dict() != draft.get("postprocessing"):
                raise ValueError("Save postprocessing settings before evaluating")
            provider = getattr(context.engine, "validation_prediction_pairs", None)
            if provider is None:
                raise ValueError("This engine cannot reliably provide native validation predictions")
            pairs = provider(state.dataset, context.folds)
            value = evaluate(recipe, self.postprocessing_outputs(state, context), pairs, context.identity,
                             {r["fold"]: r["metrics"] for r in report["folds"]}, cancel)
            value["history_sha256"] = self._validation_history(context)
            if cancel is not None and cancel.is_set():
                raise ValueError("Postprocessing evaluation cancelled before publication")
            atomic_json(context.root / "postprocessing-evaluation.json", value)
            self._postprocessing_evaluations.clear()
            return value

    def missing_fields(self, draft):
        return [label for field, label in REQUIRED_FIELDS.items() if not draft["fields"][field].strip()]

    def technical_metadata(self, state, context, report, bundle=None, draft=None):
        from piriview.ai.training_models import effective_task
        stage = state.pipeline.get_stage(TRAINING_STAGE_ID).configuration
        snapshot = state.dataset.snapshot
        identity = context.engine.training_identity(state.dataset, state.pipeline)
        config = state.configuration
        task = effective_task(config)
        parameters = thaw_json(stage.parameters)
        for key in ("output_directory", "preprocessing_directory", "preprocessing_source"):
            parameters.pop(key, None)
        inputs = [] if task is None else [asdict(v) for v in task.selected("input")]
        targets = [] if task is None else [asdict(v) for v in task.selected("target")]
        trained = [r["fold"] for r in report["folds"] if r["state"] == "completed"]
        train_cases = {case for i in trained for case in context.plan.folds[i].training}
        validated = {case for r in report["folds"] if r["metrics"] for case in context.plan.folds[r["fold"]].validation}
        population = population_summary(snapshot, train_cases)
        population["per_fold_case_counts"] = [dict(fold=i, training=len(f.training), validation=len(f.validation))
                                               for i, f in enumerate(context.plan.folds)]
        artifacts = [] if bundle is None else [a.to_dict() for c in bundle.components for a in c.artifacts]
        deployment = (dict(strategy=draft["strategy"], folds=draft["selected"]) if bundle is None and draft
                      else {} if bundle is None else bundle.configuration)
        provider_training = deployment.get("training", {})
        provider_preprocessing = deployment.get("preprocessing", {})
        runtime_evidence = [dict(fold=r["fold"], **r["result"]["reproducibility"])
                            for r in report["folds"] if r["state"] == "completed" and r["result"].get("reproducibility")]
        metadata = dict(
            schema_version=1, source_type="piriview_trained", experiment_id=state.selected_experiment_id,
            experiment_name=state.selected_experiment.name, configuration_identity=context.identity,
            identity=dict(model_id=model_id(draft["fields"]["name"]) if draft and draft["fields"]["name"].strip() else None,
                          source_type="piriview_trained", created_at=None if draft is None else draft["created_at"],
                          finalized_at=None if draft is None else draft["finalized_at"]),
            training_population=population,
            dataset=dict(dataset_id=snapshot.dataset_id, name=snapshot.metadata.get("name"), revision=snapshot.revision,
                         case_count=len(snapshot.cases), portable_dataset=dict(schema_version=state.dataset.package_schema_version,
                         dataset_id=snapshot.dataset_id, manifest_sha256=state.dataset.manifest_sha256),
                         selected_inputs=inputs, selected_targets=targets,
                         selected_case_fields=[] if task is None else [asdict(a) for a in task.assignments if a.variable.kind == "case_field"],
                         content_sha256=snapshot.content_sha256, manifest_sha256=state.dataset.manifest_sha256),
            engine=dict(engine_id=stage.engine_id, backend_id=stage.backend_id,
                        display_name=context.engine.descriptor.display_name,
                        framework=bundle.components[0].adapter.framework if bundle else None,
                        required_runtime_capabilities=["infer"], model_id=parameters.get("model_id"),
                        model_name=report["model_name"],
                        configuration=parameters.get("configuration"),
                        training_dimensionality=next((m.training_dimensions for m in context.engine.training_models() if m.configuration == parameters.get("configuration")), None),
                        execution=next((m.description for m in context.engine.training_models() if m.configuration == parameters.get("configuration")), "Provider defined"),
                        version=identity.get("version"), software_versions=identity.get("runtime_versions", {})),
            task=None if task is None else task.to_dict(),
            typed_io=[] if bundle is None else [dict(task=c.task, inputs=[p.to_dict() for p in c.inputs], outputs=[p.to_dict() for p in c.outputs]) for c in bundle.components],
            preprocessing=dict(identity=identity, recipe=config.preparation.recipe.to_dict(),
                               engine_id=stage.engine_id, backend_id=stage.backend_id, version=identity.get("version"),
                               **provider_preprocessing),
            training=dict(parameters=parameters, fold_plan=context.plan.to_dict(), planned_folds=report["planned"],
                          folds_trained=trained, seed=config.preparation.seed,
                          batch_size_mode="automatic" if parameters.get("batch_size") is None else "override",
                          requested_device_mode=parameters.get("device"),
                          actual_devices={str(r["fold"]): r["resolved_device"] for r in runtime_evidence},
                          augmentation=augmentation_provenance(read_single_model_pipeline(config.pipeline)[2].augmentation),
                          **provider_training, runs=[{k: r["history"][k] for k in
                                                   ("fold", "state", "started", "ended", "epoch", "attempt")}
                                                  for r in report["folds"]]),
            deployment=deployment,
            artifacts=dict(files=artifacts, total_bytes=sum(a["size_bytes"] for a in artifacts),
                           model_fingerprint=record_digest(artifacts) if artifacts else None,
                           package_contents=["model.json", *[a["path"] for a in artifacts]]),
            software=dict(piriview_version=__import__("piriview").__version__, engine_version=identity.get("version"),
                          runtime_versions=identity.get("runtime_versions", {}), per_fold_runtime=runtime_evidence),
            validation=dict(completed=report["completed"], planned=report["planned"],
                            unique_validated_cases=len(validated), dataset_cases=len(snapshot.cases),
                            metric_names=list(report["aggregate"]), weighting="equal_fold", sd_ddof=0,
                            coverage=report["coverage"], aggregate=report["aggregate"],
                            folds=[{k: r[k] for k in ("fold", "state", "metrics", "per_class", "validation")}
                                   for r in report["folds"]]),
        )
        recipe = PostprocessingRecipe.from_dict(None if draft is None else draft.get("postprocessing"))
        processing = self.postprocessing_report(state, context, recipe)
        metadata["postprocessing"] = dict(**processing,
            summary=recipe_summary(recipe, self.postprocessing_outputs(state, context)),
            deployment_status="Included in deployment" if recipe.active and bundle else "Configured" if recipe.active else "None",
            connectivity="Face-connected: 4 in 2D / 6 in 3D; first-raster tie break",
            evaluation_scope="Per-fold validation; not an independent deployment-ensemble evaluation")
        if processing["evaluation"] is not None:
            metadata["validation"]["postprocessed"] = processing["evaluation"]
        return metadata

    def package(self, state, context, report, draft, bundle):
        provenance = self.technical_metadata(state, context, report, bundle, draft)
        return registry_package(draft, provenance, bundle.components,
                                status="PiriView-trained; validation described in registry",
                                lineage=dict(source_type="piriview_trained", experiment_id=state.selected_experiment_id))

    def _finalized(self, state, draft):
        if self.execution.busy():
            raise ValueError("Wait for training and cleanup before finalizing the model")
        context, report = self.inspect(state)
        if context is None or context.identity != draft["identity"]:
            raise ValueError("Configuration changed; review the current candidate")
        saved = self.draft(context)
        if saved.get("postprocessing") != draft.get("postprocessing"):
            raise ValueError("Save postprocessing settings before finalizing")
        recipe = PostprocessingRecipe.from_dict(draft.get("postprocessing"))
        self.postprocessing_report(state, context, recipe, verify_hash=True)
        bundle = self.candidate(state, context, report, draft)
        if self.missing_fields(draft):
            raise ValueError("Required to finalize: " + ", ".join(self.missing_fields(draft)))
        if draft["finalized_at"] is None:
            draft["finalized_at"] = now()
            self.save_draft(context, draft)
        return context, self.package(state, context, report, draft, bundle), bundle

    def save_model(self, state, draft, destination, cancel=None):
        """Export the common model.json folder package without installing a model."""
        from piriview.ai.builder import ModelPackageBuilder
        from piriview.ai.registry import LocalModelRegistry
        import tempfile
        with RegistryMutationLock(experiment_lock_path(state), timeout_seconds=0):
            context, package, bundle = self._finalized(state, draft)
            def export(registry):
                return ModelPackageBuilder(registry).export_folder(package, context.root, Path(destination),
                    privacy_license_reviewed=True, artifact_sources=bundle.sources,
                    cancel_requested=(lambda: False) if cancel is None else cancel.is_set)
            if self.registry is not None:
                path = export(self.registry)
            else:
                with tempfile.TemporaryDirectory(prefix="piriview-export-check-") as directory:
                    path = export(LocalModelRegistry(Path(directory)))
            receipt = dict(draft, saved=dict(path=str(path), package_sha256=record_digest(package)))
            try:
                self.save_draft(context, receipt)
            except (OSError, ValueError) as error:
                raise SavedModelReceiptError(path, error) from error
            return path

    def register(self, state, draft, cancel=None):
        if self.registry is None:
            raise ValueError("The AI Models registry is unavailable in this session")
        with RegistryMutationLock(experiment_lock_path(state), timeout_seconds=0):
            context, package, bundle = self._finalized(state, draft)
            sources = bundle.sources
            saved = draft.get("saved")
            if saved and saved["package_sha256"] == record_digest(package):
                folder = safe_path(Path(saved["path"]))
                if (folder / "model.json").is_file() and decode_record((folder / "model.json").read_bytes()) == package:
                    sources = {a.artifact_id: folder / a.path for c in package.components for a in c.artifacts}
            entry = self.registry.register_package(package, sources,
                                                   cancel_requested=None if cancel is None else cancel.is_set)
            # A successful model installation is already durable. This is only a
            # convenience receipt; a source-draft write error cannot roll it back.
            receipt = dict(draft, registered=dict(install_id=entry.install_id, package_sha256=entry.package_sha256))
            try:
                self.save_draft(context, receipt)
            except (OSError, ValueError) as error:
                raise RegisteredModelReceiptError(entry, error) from error
            return entry
