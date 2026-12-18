"""Read the bounded metadata record for this image in a native PiriView case export."""
from dataclasses import dataclass
from hashlib import sha256
import json

import numpy as np

from piriview.core.quantities import ValueSemantics
from .calibration import QuantitativeCalibration, calibration_matches_modality
from .pet import PetValueUnits


@dataclass(frozen=True)
class ExportMetadata:
    modality: str
    calibration: QuantitativeCalibration | None
    semantics: ValueSemantics | None
    pet_units: PetValueUnits
    hu_conflict: str | None
    digest: str


def read_export_metadata(path, volume, *, cancel=None):
    if path.parent.name != 'images':
        return None
    manifest = path.parent.parent / 'case_manifest.json'
    if not manifest.is_file():
        return None
    with manifest.open('rb') as stream:
        payload = stream.read(8 * 1024**2 + 1)
    if len(payload) > 8 * 1024**2:
        raise ValueError('PiriView case manifest exceeds the 8 MiB metadata limit')
    try:
        document = json.loads(payload)
    except (ValueError, UnicodeError):
        return None
    if not isinstance(document, dict) or document.get('format') != 'PiriView image and segmentation export':
        return None
    relative = 'images/' + path.name
    images = document.get('images')
    hashes = document.get('sha256')
    if not isinstance(images, list) or not isinstance(hashes, dict):
        raise ValueError('Invalid PiriView export image list or artifact hashes')
    rows = [v for v in images if isinstance(v, dict) and v.get('file') == relative]
    if not rows:
        return None
    if len(rows) != 1 or document.get('schema_version') != 1:
        raise ValueError('Ambiguous or unsupported PiriView export metadata')
    row, = rows
    from piriview.core.cancellation import check_cancel
    digest = sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(4 * 1024**2), b''):
            check_cancel(cancel)
            digest.update(block)
    if digest.hexdigest() != hashes.get(relative):
        raise ValueError('NIfTI bytes differ from the PiriView case manifest')
    affine = np.asarray(row['affine_lps_mm'], dtype=float)
    if (row['shape_zyx'] != list(volume.shape) or affine.shape != (4, 4) or
            not np.allclose(affine, volume.affine, rtol=1e-7, atol=1e-4)):
        raise ValueError('NIfTI geometry differs from the PiriView case manifest')
    modality = row.get('modality')
    if not isinstance(modality, str) or not modality.strip() or len(modality) > 64:
        raise ValueError('Invalid PiriView export modality')
    calibration = QuantitativeCalibration.from_record(tuple(row['calibration'])) if row.get('calibration') else None
    meaning = row.get('value_semantics')
    semantics = ValueSemantics(**dict(meaning, evidence=tuple(meaning['evidence']))) if meaning else None
    if (not calibration_matches_modality(modality, calibration) or
            calibration and semantics and calibration.semantics != semantics):
        raise ValueError('Conflicting PiriView export quantity and calibration')
    # Older standalone exports already contain the final scalar samples.
    # Preserve the recorded meaning and never replay a numerical mapping.
    if semantics and semantics.legacy_unvalidated:
        if (modality != 'OT' or calibration or semantics.unit_code != 'source_value'
                or not semantics.mapping_applied or semantics.mapping_version != '1'):
            raise ValueError('Conflicting legacy scalar export metadata')
    elif 'experimental_mapping' in row:
        raise ValueError('Missing legacy scalar export metadata')
    hu_conflict = row.get('ct_hu_conflict')
    if hu_conflict is not None and (not isinstance(hu_conflict, str) or len(hu_conflict) > 512):
        raise ValueError('Invalid PiriView CT/HU source evidence')
    pet_record = row.get('pet_units') or {}
    if (not isinstance(pet_record, dict) or set(pet_record) - {'code', 'suv_type', 'consistent'}
            or any(not isinstance(pet_record.get(key, ''), str) for key in ('code', 'suv_type'))
            or type(pet_record.get('consistent', True)) is not bool):
        raise ValueError('Invalid PiriView export PET unit metadata')
    if modality not in ("CT", "IMAGE"):
        hu_conflict = f"Original PiriView export modality {modality!r} is incompatible with a CT channel"
    fields = {k: row.get(k) for k in ('modality', 'calibration', 'value_semantics', 'pet_units', 'ct_hu_conflict')}
    digest = sha256(json.dumps(fields, sort_keys=True, allow_nan=False).encode()).hexdigest()
    return ExportMetadata(modality, calibration, semantics, PetValueUnits(**pet_record), hu_conflict, digest)
