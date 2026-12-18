"""Immutable single-component reference inputs and unadopted native-grid results."""
from dataclasses import dataclass, field
from pathlib import Path
import hashlib
import json
import math
import stat

import numpy as np

from piriview.core.snapshots import QuantitativeSnapshot
from piriview.core.provenance import Attribution, LEGACY_ATTRIBUTION
from piriview.ai.execution.geometry import SpatialData, validated_affine
from .model_worker import check_score_bytes, check_volume_bytes
from .qualification import validate_model_result


@dataclass(frozen=True, eq=False)
class PredictionInput:
    snapshot: QuantitativeSnapshot = field(repr=False)
    epoch: int
    slice_index: int | None = None
    hu_confirmed: bool = False
    slice_field_id: str | None = None
    slice_metadata: str | None = field(default=None, repr=False)
    slice_case_id: str | None = None
    slice_image_id: str | None = None
    slice_image_sha256: str | None = None

    def validate(self, component):
        if not isinstance(self.snapshot, QuantitativeSnapshot) or self.hu_confirmed is not True:
            raise ValueError("Review and confirm the original CT/HU source and model compatibility first.")
        values = self.snapshot.values
        if (values.ndim != 3 or values.dtype.kind not in 'iuf' or any(not 1 <= v <= 16384 for v in values.shape)):
            raise ValueError("Expected a scalar 3D image with 1 to 16,384 samples per axis.")
        check_volume_bytes(values.size, values.nbytes)
        validated_affine(np.asarray(self.snapshot.affine).reshape(4, 4))
        semantics = self.snapshot.semantics
        calibrated_hu = (semantics.quantity, semantics.unit_code) == ('attenuation', 'HU')
        reviewed_source = (semantics.quantity in {'unknown', 'image_intensity', 'ct_attenuation'}
                           and semantics.unit_code in {'source_value', 'HU'})
        reason = self.snapshot.dicom_hu_conflict
        if reason or not (calibrated_hu or reviewed_source):
            reason = reason or "the source declares a different physical quantity or unit"
            raise ValueError(f"Incompatible CT/HU source (quantity={semantics.quantity!r}, "
                             f"unit={semantics.unit_code!r}): {reason}.")
        channel = component['inputs'][0]['channels'][0]
        selected = component.get('adapter', {}).get('representation_mode') == 'selected_slices'
        trained_channel = (selected and channel['name'].startswith('PiriViewZScore_')
                           and channel['quantity'] == 'intensity'
                           and channel['unit'] == 'unspecified')
        if not trained_channel and (channel['name'].casefold() != 'ct' or channel['quantity'] not in {'unknown', 'image_intensity', 'ct_attenuation'} or channel['unit'] not in {'unknown', 'HU'}):
            raise ValueError(f"Reference prediction requires a reviewed CT/HU model channel. "
                             f"Detected name={channel['name']!r}, quantity={channel['quantity']!r}, "
                             f"unit={channel['unit']!r}.")
        two_d = component['inputs'][0]['spatial_dimensions'] == 2
        if selected and (self.slice_metadata is None or self.slice_field_id is None
                         or self.slice_case_id is None or self.slice_image_id is None
                         or self.slice_image_sha256 is None):
            raise ValueError('Bind a PiriView slice-metadata Text field for this selected-slice model.')
        if selected:
            from piriview.ai.training.selected_slices import parse_slice
            item = parse_slice(self.slice_metadata, case_id=self.slice_case_id,
                field_id=self.slice_field_id, image_id=self.slice_image_id,
                source_sha256=self.slice_image_sha256, shape=values.shape,
                affine=np.asarray(self.snapshot.affine).reshape(4, 4))
            if item.axis != 'axial' or item.index != self.slice_index:
                raise ValueError('Selected slice input does not match the bound axial metadata.')
        if two_d:
            if type(self.slice_index) is not int or not 0 <= self.slice_index < values.shape[0]:
                raise ValueError("Select one explicit original axial slice for this 2D component.")
        elif self.slice_index is not None:
            raise ValueError("The 3D component requires the whole original volume.")

    def spatial(self):
        snapshot = self.snapshot
        affine = np.asarray(snapshot.affine).reshape(4, 4)
        if self.slice_index is None:
            return SpatialData.original(snapshot.values, affine)
        k = self.slice_index
        shifted = affine.copy()
        shifted[:3, 3] = (affine @ [0, 0, k, 1])[:3]
        return SpatialData(snapshot.values[k:k+1], shifted, snapshot.values.shape, affine, k)


@dataclass(frozen=True, eq=False)
class PendingPrediction:
    job_id: str
    epoch: int
    source: PredictionInput = field(repr=False)
    labels: SpatialData = field(repr=False)
    evidence_json: str
    output_id: str = 'labels'
    initiated_by: Attribution = LEGACY_ATTRIBUTION
    source_content_sha256: str = ''
    source_geometry_sha256: str = ''
    run_evidence_json: str | None = None


def _hash(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        while block := stream.read(1024**2):
            digest.update(block)
    return digest.hexdigest()


def stage_input(source, directory, cancel):
    data = source.spatial()
    if cancel.is_set():
        raise ValueError('Prediction cancelled before input staging.')
    path = directory / 'input.npy'
    # No display normalization or resampling. Stock preprocessing receives originals.
    np.save(path, data.values, allow_pickle=False)
    return {'sha256': _hash(path), 'size_bytes': path.stat().st_size,
            'shape': list(data.values.shape), 'dtype': data.values.dtype.str,
            'affine_lps': data.affine.tolist(), 'spacing_zyx': list(data.spacing_zyx)}


def validate_prediction(result, request, interpreter, directory, source):
    if not isinstance(result, dict) or 'prediction' not in result:
        raise ValueError('Missing prediction response.')
    # Reuse the exact model/runtime/device evidence validator for the fresh smoke
    # performed in this job, with the prediction-specific fields checked here.
    if result.get('patient_data_used') is not True or result.get('check') not in {'prediction_passed', 'unavailable'}:
        raise ValueError('Invalid prediction operation claim.')
    if request['protocol'] == 4:
        from .setup import validate_setup
        validate_setup(result, request)
    smoke_result = {k: v for k, v in result.items() if k not in
                    ({'prediction', 'setup_reused', 'setup_origin'} if request['protocol'] == 4 else {'prediction'})}
    smoke_result['patient_data_used'] = False
    if smoke_result['check'] == 'prediction_passed':
        smoke_result['check'] = 'model_smoke_passed'
    validate_model_result(smoke_result, request, interpreter, directory)
    input_path = directory / 'input.npy'
    input_info = input_path.lstat()
    if (not stat.S_ISREG(input_info.st_mode) or getattr(input_info, 'st_file_attributes', 0) & 0x400
            or input_info.st_size != request['source']['size_bytes']
            or _hash(input_path) != request['source']['sha256']):
        raise ValueError('Original input changed during execution.')
    if result['check'] == 'unavailable':
        if result['prediction'] is not None:
            raise ValueError('A failed prediction cannot publish labels.')
        return None
    if result['versions']['nnunetv2'] != '2.8.1':
        raise ValueError('Unreviewed prediction API version.')
    p = result['prediction']
    keys = {'source_sha256', 'sha256', 'size_bytes', 'shape', 'affine_lps', 'dtype',
            'preprocessing_passes', 'accumulation_device', 'transpose_forward', 'transpose_backward',
            'shape_before_cropping', 'crop_bbox', 'shape_after_cropping', 'preprocessed_shape'}
    if not isinstance(p, dict) or set(p) != keys:
        raise ValueError('Invalid prediction transport schema.')
    if (p['source_sha256'] != request['source']['sha256'] or p['shape'] != request['source']['shape']
            or p['affine_lps'] != request['source']['affine_lps'] or p['dtype'] != 'uint16'
            or type(p['preprocessing_passes']) is not int or p['preprocessing_passes'] != 1
            or p['accumulation_device'] != 'cpu'):
        raise ValueError('Prediction source, geometry or preprocessing binding differs.')
    forward, backward = p['transpose_forward'], p['transpose_backward']
    if any(not isinstance(v, list) or len(v) != 3 or any(type(i) is not int for i in v) or sorted(v) != [0, 1, 2]
           for v in (forward, backward)) or [forward[i] for i in backward] != [0, 1, 2]:
        raise ValueError('Invalid prediction axis transform.')
    plans = json.loads((directory / 'plans').read_text(encoding='utf-8'))
    if forward != plans['transpose_forward'] or backward != plans['transpose_backward']:
        raise ValueError('Prediction axis transform differs from the exact plans.')
    shape = request['source']['shape']
    if p['shape_before_cropping'] != [shape[i] for i in forward]:
        raise ValueError('Invalid inverse crop source shape.')
    bbox, cropped = p['crop_bbox'], p['shape_after_cropping']
    if (not isinstance(bbox, list) or len(bbox) != 3 or not isinstance(cropped, list) or len(cropped) != 3
            or any(not isinstance(pair, list) or len(pair) != 2 or any(type(v) is not int for v in pair)
                   or not 0 <= pair[0] < pair[1] <= shape[forward[i]] or cropped[i] != pair[1]-pair[0]
                   for i, pair in enumerate(bbox))):
        raise ValueError('Invalid inverse crop bounds.')
    projected = p['preprocessed_shape']
    if not isinstance(projected, list) or len(projected) != 3 or any(type(v) is not int or v < 1 for v in projected):
        raise ValueError('Invalid preprocessed extent.')
    component = request['model']['component']
    check_score_bytes(math.prod(shape), math.prod(projected), len(component['outputs'][0]['labels']))
    path = directory / 'labels.npy'
    info = path.lstat()
    limit = int(np.prod(shape)) * 2 + 4096
    if (not stat.S_ISREG(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400
            or info.st_size > limit or info.st_size != p['size_bytes'] or _hash(path) != p['sha256']):
        raise ValueError('Unsafe, oversized or changed prediction transport.')
    values = np.load(path, allow_pickle=False, mmap_mode='r')
    if values.dtype != np.uint16 or list(values.shape) != shape:
        raise ValueError('Prediction dtype or shape mismatch.')
    return source.spatial().with_labels(values, [v['value'] for v in component['outputs'][0]['labels']],
                                       require_foreground=component['empty_prediction_policy'] == 'failure')
