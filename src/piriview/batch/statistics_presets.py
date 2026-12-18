"""Portable, bounded preset files; existing plan/profile validators own settings."""
import json
from dataclasses import replace
from pathlib import Path
from piriview.batch.statistics import StatisticsPlan
from piriview.quantification.export_profile import StatisticsExportProfile
from piriview.quantification.exporting import _atomic_target, _publish, _sync_file
from piriview.quantification.runs import canonical_bytes

FORMAT = 'PiriView batch statistics preset'
LIMIT = 1024 * 1024


def save_preset(path, value, *, overwrite=False):
    if isinstance(value, StatisticsPlan):
        # Presets are reusable calculation choices, never case-specific bindings.
        kind, settings = 'calculation', replace(value, case_selections=()).to_record()
    elif isinstance(value, StatisticsExportProfile):
        kind, settings = 'export', value.record()
    else:
        raise ValueError('Unsupported statistics preset')
    data = canonical_bytes(dict(format=FORMAT, schema_version=1, kind=kind, settings=settings))
    if len(data) > LIMIT:
        raise ValueError('Statistics preset exceeds 1 MiB')
    target, temporary = _atomic_target(path, overwrite)
    try:
        temporary.write_bytes(data)
        _sync_file(temporary)
        _publish(temporary, target, overwrite)
    finally:
        temporary.unlink(missing_ok=True)


def load_preset(path, kind):
    path = Path(path)
    if path.is_symlink() or path.stat().st_size > LIMIT:
        raise ValueError('Invalid statistics preset file')
    data = json.loads(path.read_bytes())
    if (type(data) is not dict or set(data) != {'format', 'schema_version', 'kind', 'settings'} or
            data['format'] != FORMAT or type(data['schema_version']) is not int or data['schema_version'] != 1 or data['kind'] != kind):
        raise ValueError('Choose a PiriView ' + kind + ' preset')
    owner = {'calculation': StatisticsPlan, 'export': StatisticsExportProfile}.get(kind)
    if owner is None:
        raise ValueError('Invalid preset kind')
    return owner.from_record(data['settings'])
