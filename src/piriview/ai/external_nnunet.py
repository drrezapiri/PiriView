"""Recognize local nnU-Net results without importing the engine or loading checkpoints."""
from dataclasses import dataclass
import hashlib
from itertools import islice
import math
from pathlib import Path
import re

from .experiments.results import USER_FIELDS, model_id, registry_package, validate_registry_semantics
from .postprocessing import PostprocessingRecipe
from .training.folds import atomic_json
from .contracts import record_digest, strict_json_loads
from .contracts.common import MAX_JSON_BYTES
from .contracts.package import ModelComponent
from .execution.preflight import SUPPORTED_CONFIGURATIONS, component_problems, metadata_problems
from .registry import IntegrityState
from .registry.service import _hash_regular_file, _safe_artifact_source, _safe_directory
from .runtime.model_worker import SUPPORTED_TRAINERS

CHECKPOINTS = ('checkpoint_final.pth', 'checkpoint_best.pth', 'checkpoint_latest.pth')
DATASET = re.compile(r'Dataset([0-9]{3,})_[^/\\]+')
FOLD = re.compile(r'fold_(0|[1-9][0-9]?)')


def children(folder):
    entries = list(islice(folder.iterdir(), 513))
    if len(entries) > 512:
        raise ValueError("More than 512 directory entries. Select the specific trainer result folder.")
    return entries


def candidate_paths(folder):
    root = _safe_directory(Path(folder))
    if FOLD.fullmatch(root.name) or (root/'plans.json').exists() or not DATASET.fullmatch(root.name):
        return [root]
    matches = sorted((p for p in children(root) if '__' in p.name and p.is_dir()), key=lambda p: p.name)
    if not matches:
        raise ValueError("Select an nnU-Net trainer/configuration folder containing plans.json, dataset.json and fold_N.")
    return matches


def read_metadata(path):
    source = _safe_artifact_source(path)
    with source.open('rb') as stream:
        data = stream.read(MAX_JSON_BYTES + 1)
    value = strict_json_loads(data)
    if not isinstance(value, dict):
        raise ValueError(f"{path.name} must contain a JSON object.")
    return value, hashlib.sha256(data).hexdigest()


def stamp(path):
    info = _safe_artifact_source(path).stat()
    return info.st_size, info.st_mtime_ns, info.st_dev, info.st_ino, info.st_ctime_ns


@dataclass(frozen=True)
class ExternalResult:
    root: Path
    dataset_name: str
    plans_name: str
    trainer: str
    configuration: str
    plans: dict
    dataset: dict
    metadata_hashes: dict
    folds: dict

    def component(self, choices, artifacts):
        names = set(choices.values())
        selection = dict(checkpoint_name=next(iter(names))) if len(names) == 1 else dict(checkpoint_names=choices)
        channel = self.dataset['channel_names']['0']
        labels = sorted(self.dataset['labels'].items(), key=lambda item: item[1])
        return ModelComponent.from_dict(dict(
            component_id='model', task='segmentation',
            inputs=[dict(name='image', kind='image', required=True, spatial_dimensions=3,
                         channels=[dict(name=channel, quantity='ct_attenuation', unit='HU')],
                         geometry='original_reviewed_grid')],
            outputs=[dict(name='labels', kind='labelmap', required=True, spatial_dimensions=3,
                          geometry='same_as:image', coverage='whole_input',
                          labels=[dict(name=name, value=value) for name, value in labels])],
            adapter=dict(id='nnunet.v2', api_version=1, framework='nnunetv2',
                         qualified_runtime_profile='local_nnunet', configuration=self.configuration,
                         trainer=self.trainer, dataset_id=DATASET.fullmatch(self.dataset_name)[1],
                         folds=list(choices), preprocessing_owner='adapter', test_time_augmentation=False, **selection),
            artifacts=artifacts, empty_prediction_policy='valid_empty',
            capabilities={name: dict(status='supported' if name == 'infer' else 'undocumented',
                                     reason='Fixed nnU-Net adapter; loading requires qualification.' if name == 'infer'
                                     else 'External deployment only.') for name in
                          ('infer', 'train_from_scratch', 'initialize_pretrained', 'resume_checkpoint')}
        ), '/components/0')


def discover(folder):
    paths = candidate_paths(folder)
    if len(paths) != 1:
        raise ValueError("Several nnU-Net results found. Choose one trainer/configuration.")
    root = _safe_directory(paths[0])
    selected_fold = root.name if FOLD.fullmatch(root.name) else None
    if selected_fold:
        root = _safe_directory(root.parent)
    plans, plans_sha = read_metadata(root/'plans.json')
    dataset, dataset_sha = read_metadata(root/'dataset.json')
    name = plans.get('dataset_name')
    if not isinstance(name, str) or not DATASET.fullmatch(name):
        raise ValueError("plans.json must identify the original DatasetNNN_Name.")
    if DATASET.fullmatch(root.parent.name) and root.parent.name != name:
        raise ValueError("The dataset folder and plans.json identify different datasets.")
    if dataset.get('name', name) != name and DATASET.fullmatch(str(dataset.get('name', ''))):
        raise ValueError("dataset.json and plans.json identify different datasets.")
    trainer, separator, suffix = root.name.partition('__')
    if not separator or trainer not in SUPPORTED_TRAINERS:
        raise ValueError("Unsupported trainer folder. Supported trainers are " + ", ".join(SUPPORTED_TRAINERS))
    plans_name = plans.get('plans_name')
    configs = plans.get('configurations')
    if not isinstance(plans_name, str) or not plans_name or not isinstance(configs, dict):
        raise ValueError("plans.json must declare plans_name and configurations.")
    matches = [cfg for cfg in SUPPORTED_CONFIGURATIONS if cfg in configs and suffix in
               (f'{plans_name}__{cfg}', f'{plans_name}_{cfg}')]
    if len(matches) != 1:
        raise ValueError("Folder configuration/plans name differs from plans.json or is unsupported. "
                         "Expected trainer__plans__configuration or trainer__plans_configuration.")
    cfg = matches[0]
    channels = dataset.get('channel_names')
    if not isinstance(channels, dict) or set(channels) != {'0'} or str(channels['0']).casefold() != 'ct':
        raise ValueError("PiriView's prediction workflow requires one CT channel declared in dataset.json.")
    labels = dataset.get('labels')
    if (not isinstance(labels, dict) or not 2 <= len(labels) <= 256 or 'ignore' in labels
            or any(type(v) is not int for v in labels.values()) or labels.get('background') != 0
            or sorted(labels.values()) != list(range(len(labels)))):
        raise ValueError("Expected contiguous integer segmentation labels starting at background 0; region/ignore labels are unsupported.")
    folds = {}
    for entry in children(root):
        match = FOLD.fullmatch(entry.name)
        if not match or (selected_fold and entry.name != selected_fold):
            continue
        fold = _safe_directory(entry)
        folds[match[1]] = {n: stamp(fold/n) for n in CHECKPOINTS if (fold/n).exists()}
    if not any(folds.values()):
        raise ValueError("No numbered fold with checkpoint_final.pth, checkpoint_best.pth or checkpoint_latest.pth.")
    result = ExternalResult(root, name, plans_name, trainer, cfg, plans, dataset,
                            {'plans.json': plans_sha, 'dataset.json': dataset_sha},
                            dict(sorted(folds.items(), key=lambda item: int(item[0]))))
    defaults = {fold: next(iter(files)) for fold, files in result.folds.items() if files}
    component = result.component(defaults, [])
    issues = metadata_problems(component, plans, dataset)
    if issues:
        raise ValueError(' '.join(issues))
    config = configs[cfg]
    dims = 2 if cfg == '2d' else 3
    spacing = config.get('spacing')
    if (not isinstance(spacing, list) or len(spacing) != dims
            or any(type(v) not in (float, int) or not math.isfinite(v) or v < 1e-6 for v in spacing)):
        raise ValueError("Invalid target spacing for the selected configuration.")
    forward, backward = plans.get('transpose_forward'), plans.get('transpose_backward')
    if (any(not isinstance(p, list) or len(p) != 3 or any(type(i) is not int for i in p)
            or sorted(p) != [0, 1, 2] for p in (forward, backward))
            or [forward[i] for i in backward] != [0, 1, 2]):
        raise ValueError("Plans must declare mutually inverse source-grid axis permutations.")
    arch = config['architecture']
    if (set(arch['_kw_requires_import']) != {'conv_op', 'norm_op', 'dropout_op', 'nonlin'}
            or arch['arch_kwargs'].get('conv_op') != f'torch.nn.modules.conv.Conv{dims}d'
            or arch['arch_kwargs'].get('norm_op') != f'torch.nn.modules.instancenorm.InstanceNorm{dims}d'):
        raise ValueError("Architecture imports or layer dimensions differ from the supported configuration.")
    return result


def prepare_external(registry, result, selection, cancel_requested=lambda: False):
    if not 1 <= len(selection) <= 20 or any(n not in result.folds.get(f, {}) for f, n in selection.items()):
        raise ValueError("Choose one available checkpoint for each of 1–20 selected folds.")
    choices = dict(sorted(selection.items(), key=lambda item: int(item[0])))
    files = [('plans', 'plans', 'plans.json'), ('dataset', 'dataset_metadata', 'dataset.json')]
    files.extend((f'checkpoint-{fold}', 'checkpoint', f'fold_{fold}/{n}') for fold, n in choices.items())
    artifacts, sources = [], {}
    total = 0
    for key, role, relative in files:
        path = _safe_artifact_source(result.root / relative)
        before = stamp(path)
        total += before[0]
        if not 0 < before[0] <= min(4 * 1024**3, registry.max_artifact_bytes) or total > registry.max_package_bytes:
            raise ValueError(f"Empty or oversized model artifact or package: {relative}")
        if role == 'checkpoint' and before != result.folds[path.parent.name[5:]][path.name]:
            raise ValueError(f"{relative} changed since preview. Reopen Import folder.")
        size, digest = _hash_regular_file(path, cancel_requested)
        if before != stamp(path) or result.metadata_hashes.get(relative, digest) != digest:
            raise ValueError(f"{relative} changed since preview. Reopen Import folder.")
        sources[key] = path
        artifacts.append(dict(artifact_id=key, role=role, path=relative, size_bytes=size, sha256=digest))
    component = result.component(choices, artifacts)
    issues = component_problems(component)
    if issues:
        raise ValueError(' '.join(issues))
    return ExternalCandidate(result, choices, component, sources)


def validation_evidence(root, choices):
    """Keep only labeled fold aggregates, never patient-level rows or filenames."""
    evidence = []
    for fold in choices:
        path = root / f'fold_{fold}' / 'validation' / 'summary.json'
        row = dict(fold=int(fold), state="unknown", metrics={}, validation="No fold summary supplied")
        if path.exists():
            try:
                report, digest = read_metadata(path)
                means = report.get("foreground_mean", {})
                if not isinstance(means, dict):
                    raise ValueError("Invalid foreground_mean")
                row["metrics"] = {key: v for key, v in means.items() if key in ("Dice", "IoU")
                                  and type(v) in (float, int) and 0 <= v <= 1}
                row.update(summary_sha256=digest, validation="External fold summary; checkpoint association undocumented")
            except (ValueError, RuntimeError, OSError):
                row["validation"] = "Fold summary unreadable or unsupported"
        evidence.append(row)
    return dict(coverage="Independent validation undocumented", folds=evidence)


@dataclass
class ExternalCandidate:
    result: ExternalResult
    choices: dict
    component: ModelComponent
    sources: dict

    @property
    def fingerprint(self):
        return record_digest(self.component)

    def technical_metadata(self):
        result = self.result
        config = result.plans['configurations'][result.configuration]
        artifacts = [a.to_dict() for a in self.component.artifacts]
        ensemble = len(self.choices) > 1
        recipe = PostprocessingRecipe()
        return dict(
            schema_version=1, source_type="external_nnunet", configuration_identity=self.fingerprint,
            identity=dict(source_type="external_nnunet", dataset=result.dataset_name, trainer=result.trainer,
                          plans_name=result.plans_name, configuration=result.configuration),
            dataset=dict(name=result.dataset_name, declared_training_cases=result.dataset.get("numTraining"),
                         file_ending=result.dataset["file_ending"], dataset_json_sha256=result.metadata_hashes["dataset.json"]),
            typed_io=[dict(task=self.component.task, inputs=[p.to_dict() for p in self.component.inputs],
                           outputs=[p.to_dict() for p in self.component.outputs])],
            engine=dict(engine_id="local_nnunet", backend_id="nnunet.v2", display_name="Local nnU-Net",
                        framework="nnunetv2", configuration=result.configuration, required_prediction_version="2.8.1"),
            preprocessing=dict(preprocessor=config["preprocessor_name"], spacing=config["spacing"],
                               normalization=config["normalization_schemes"], transpose_forward=result.plans["transpose_forward"],
                               transpose_backward=result.plans["transpose_backward"], plans_sha256=result.metadata_hashes["plans.json"]),
            training=dict(trainer=result.trainer, plans_name=result.plans_name, architecture=config["architecture"],
                          planned_epochs=100 if result.trainer == "nnUNetTrainer_100epochs" else None,
                          completion="Undocumented", final_checkpoint_available={f: "checkpoint_final.pth" in result.folds[f]
                                                                                for f in self.choices}),
            validation=validation_evidence(result.root, self.choices),
            deployment=dict(engine_id="local_nnunet", folds=[int(f) for f in self.choices],
                            selected_checkpoints=self.choices, test_time_mirroring=False, coverage="whole_input",
                            method=dict(id="nnunet.v2.multifold" if ensemble else "nnunet.v2.single_fold",
                                        name="nnU-Net multi-fold ensemble" if ensemble else "nnU-Net single-fold inference",
                                        output_policy="final_per_declared_output",
                                        metadata=dict(combination="mean_prediction_logits" if ensemble else "single_prediction"))),
            postprocessing=dict(recipe=recipe.to_dict(), recipe_sha256=recipe.fingerprint, deployment_status="None",
                                summary="None", status="Not evaluated"),
            artifacts=dict(files=artifacts, total_bytes=sum(a.size_bytes for a in self.component.artifacts),
                           model_fingerprint=record_digest(artifacts)),
            software=dict(imported_with_piriview=__import__("piriview").__version__, training_runtime_version=None,
                          required_prediction_runtime="nnunetv2 2.8.1"))

    def draft_path(self, registry):
        return registry.root / "external-registry-drafts" / (self.fingerprint + ".json")

    def draft(self, registry):
        path = self.draft_path(registry)
        if path.exists():
            draft, _ = read_metadata(path)
            validate_registry_semantics(draft)
            return draft
        fields = dict.fromkeys(USER_FIELDS, "")
        fields.update(name=self.result.dataset_name, version="import-" + self.fingerprint[:12])
        return dict(fields=fields, registry_inclusion=None)

    def save_draft(self, registry, draft):
        validate_registry_semantics(draft)
        atomic_json(self.draft_path(registry), draft)

    def package(self, draft, metadata):
        validate_registry_semantics(draft)
        metadata = dict(metadata, identity=dict(metadata["identity"], model_id=model_id(draft["fields"]["name"])))
        return registry_package(draft, metadata, [self.component], status="Externally trained; independent validation undocumented",
                                lineage=dict(source_type="external_nnunet", configuration_identity=self.fingerprint))

    def register(self, registry, draft, metadata, cancel_requested):
        package = self.package(draft, metadata)
        entry = registry.register_package(package, self.sources, cancel_requested=cancel_requested, reuse_identical=True)
        if entry.integrity is not IntegrityState.VERIFIED:
            raise ValueError("The existing managed copy failed verification. Review it in AI Models.")
        return entry
