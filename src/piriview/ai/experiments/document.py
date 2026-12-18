"""Editable AI Experiment companion; immutable portable data stays separate.

Export creates an unconfigured record. Only AI Experiment edits configuration.
Bindings contain identities/hashes, not machine-specific Dataset locators.
"""
from dataclasses import asdict, dataclass
from hashlib import sha256
import os
from pathlib import Path
import tempfile
from uuid import uuid4

from piriview.ai.contracts.common import canonical_json, strict_json_loads, uuid_text
from piriview.core.provenance import attribution_from_dict

FORMAT = 'PiriView AI Experiment'
SUFFIX = '.piriexperiment.json'
MAX_BYTES = 2 * 1024**2


def companion_path(dataset_path):
    """One unambiguous adjacent file per standalone package/published version."""
    root = Path(dataset_path)
    name = root.name
    if name.lower().endswith('.piridataset'):
        name = name[:-len('.piridataset')]
    return root.with_name(name + SUFFIX)


def dataset_binding(snapshot, manifest_sha256, package_schema_version):
    return dict(dataset_id=snapshot.dataset_id, revision=snapshot.revision,
                content_sha256=snapshot.content_sha256,
                snapshot_sha256=sha256(canonical_json(snapshot.to_dict())).hexdigest(),
                manifest_sha256=manifest_sha256, package_schema_version=package_schema_version)


def initial_record(snapshot, manifest_sha256, package_schema_version, created_by):
    return dict(format=FORMAT, schema_version=1, experiment_id=str(uuid4()),
                created_by=asdict(created_by),
                dataset=dataset_binding(snapshot, manifest_sha256, package_schema_version),
                configuration=dict(preparation=None))


def record_bytes(record):
    raw = canonical_json(record) + b'\n'
    if len(raw) > MAX_BYTES:
        raise ValueError('AI Experiment companion exceeds the supported size')
    return raw


@dataclass(frozen=True)
class ExperimentDocument:
    """File-session metadata only; ExperimentState owns all editable configuration."""
    path: Path
    experiment_id: str
    created_by: object
    file_sha256: str | None

    @classmethod
    def load(cls, dataset):
        from .state import ExperimentConfiguration
        path = companion_path(dataset.path)
        if not path.exists() and not path.is_symlink():
            # Older published packages stay immutable and can be configured here.
            return cls(path, str(uuid4()), dataset.snapshot.created_by, None), ExperimentConfiguration(dataset)
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_BYTES:
            raise ValueError('Invalid AI Experiment companion file')
        raw = path.read_bytes()
        value = strict_json_loads(raw)
        if (not isinstance(value, dict) or set(value) != {
                'format', 'schema_version', 'experiment_id', 'created_by', 'dataset', 'configuration'}
                or value['format'] != FORMAT or type(value['schema_version']) is not int
                or value['schema_version'] != 1):
            raise ValueError('Unsupported AI Experiment companion format')
        uuid_text(value['experiment_id'], '/experiment_id')
        creator = attribution_from_dict(value['created_by'])
        expected = dataset_binding(dataset.snapshot, dataset.manifest_sha256, dataset.package_schema_version)
        if canonical_json(value['dataset']) != canonical_json(expected):
            raise ValueError('AI Experiment companion belongs to a different Dataset version')
        config = value['configuration']
        if not isinstance(config, dict) or 'preparation' not in config or set(config) - {'preparation', 'pipeline'}:
            raise ValueError('Unsupported AI Experiment configuration')
        reference = ExperimentConfiguration(dataset).to_dict()['dataset']
        configuration = ExperimentConfiguration.from_dict(dict(config, dataset=reference), dataset=dataset)
        return cls(path, value['experiment_id'], creator, sha256(raw).hexdigest()), configuration

    def save(self, configuration):
        """Atomic, explicit save; never overwrite an externally changed companion."""
        from .state import ExperimentConfiguration
        if not isinstance(configuration, ExperimentConfiguration) or configuration.dataset is None:
            raise ValueError('Import a Dataset before saving an experiment')
        dataset = configuration.dataset
        if self.path != companion_path(dataset.path):
            raise ValueError('Experiment document belongs to a different Dataset')
        if self.path.is_symlink() or any(parent.is_symlink() for parent in self.path.parents):
            raise ValueError('AI Experiment companion cannot use symbolic links')
        value = configuration.to_dict()
        value.pop('dataset')  # Rebind to the explicitly verified portable input on open.
        record = dict(format=FORMAT, schema_version=1, experiment_id=self.experiment_id,
                      created_by=asdict(self.created_by),
                      dataset=dataset_binding(dataset.snapshot, dataset.manifest_sha256,
                                              dataset.package_schema_version), configuration=value)
        raw = record_bytes(record)
        # Serialize writers without involving a BatchStore or its access controls.
        from piriview.ai.registry.locking import RegistryMutationLock
        lock_path = self.path.with_name(self.path.name + '.lock')
        if lock_path.is_symlink():
            raise ValueError('AI Experiment lock cannot be a symbolic link')
        with RegistryMutationLock(lock_path, timeout_seconds=0):
            if self.file_sha256 is None:
                if self.path.exists() or self.path.is_symlink():
                    raise FileExistsError('Experiment companion appeared; import again before saving')
            elif (self.path.is_symlink() or not self.path.is_file() or self.path.stat().st_size > MAX_BYTES
                  or sha256(self.path.read_bytes()).hexdigest() != self.file_sha256):
                raise ValueError('Experiment companion changed outside this session; import again before saving')
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(dir=self.path.parent, prefix='.piriexperiment-', delete=False) as stream:
                    temporary = Path(stream.name)
                    stream.write(raw); stream.flush(); os.fsync(stream.fileno())
                if self.file_sha256 is None and (self.path.exists() or self.path.is_symlink()):
                    raise FileExistsError('Experiment companion appeared; nothing was replaced')
                os.replace(temporary, self.path)
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
        return ExperimentDocument(self.path, self.experiment_id, self.created_by, sha256(raw).hexdigest())
