"""Strict JSON metadata codec. Arrays are separate, non-pickled archive members."""
from dataclasses import asdict
import hashlib
import math
import re
import numpy as np
from piriview import __version__
from piriview.core.display import PetDisplay
from piriview.core.fusion import FusionDisplay
from piriview.core.workspace import WorkspacePresentation
from piriview.fusion.models import FusionSeriesDescriptor
from piriview.imaging.file_models import FileSeriesDescriptor, ImageKind
from piriview.imaging.models import DicomInstanceDescriptor, DicomSeriesDescriptor
from piriview.imaging.relationships import CoordinateLink
from piriview.imaging.transforms import RigidTransform
from piriview.segmentation.models import LabelMap, SegmentAssociation, SegmentLabel
from piriview.project.model import ProjectDocument, SeriesRecord, SourceReference
from piriview.project.workspaces import decode_workspace_state, encode_workspace_state
from piriview.vascular.models import VascularAnnotations
from piriview.project.measurements import encode_measurements, decode_measurements
from piriview.project.migrations import CURRENT_PROJECT_FORMAT_VERSION
from piriview.three_d.models import SceneState
from piriview.core.provenance import attribution_from_dict, project_provenance_from_dict
from piriview.segmentation.arrays import chunks, label_values
from piriview.project.statistics import encode_archive, decode_archive


def array_hash(values, dtype=None):
    if dtype is not None and np.dtype(dtype) != values.dtype:
        digest = hashlib.sha256()
        for block in chunks(values, dtype):
            digest.update(memoryview(block).cast('B'))
        return digest.hexdigest()
    return hashlib.sha256(memoryview(np.ascontiguousarray(values)).cast('B')).hexdigest()


def to_manifest(document, *, mask_dtypes=None):
    if document.project_format_version != CURRENT_PROJECT_FORMAT_VERSION:
        raise ValueError("Save requires the current project format")
    series = []
    for item in document.series:
        d = item.descriptor
        kind = 'dicom' if isinstance(d, DicomSeriesDescriptor) else 'fusion' if isinstance(d, FusionSeriesDescriptor) else 'file'
        metadata = asdict(d)
        series.append(dict(kind=kind, descriptor=metadata, file_keys=item.file_keys, fingerprint=item.fingerprint, calibration=item.calibration))
    masks = []
    for i, mask in enumerate(document.masks):
        dtype = mask.values.dtype if mask_dtypes is None else mask_dtypes[i]
        masks.append(dict(segmentation_id=mask.segmentation_id, source_path=mask.source_path, name=mask.name,
            target_dataset_id=mask.target_dataset_id, labels=[asdict(x) for x in mask.labels],
            association=mask.association, opacity=mask.opacity,
            associations=[asdict(x) for x in mask.image_associations], affine=mask.affine.tolist(),
            created_by=asdict(mask.created_by),
            prediction_provenance=None if mask.prediction_provenance is None else mask.prediction_provenance.to_dict(),
            geometry_provenance=None if mask.geometry_provenance is None else mask.geometry_provenance.to_dict(),
            member=f'masks/{i}.npy', shape=mask.values.shape,
            dtype=dtype.str, sha256=array_hash(mask.values, dtype)))
    return dict(format='PiriView workspace', project_format_version=document.project_format_version,
        application_version=__version__, image_storage='references', sources=[asdict(x) for x in document.sources],
        series=series, masks=masks, links=[asdict(x) for x in document.links], navigation=document.navigation,
        vascular_annotations=document.vascular_annotations.to_dict(),
        workspace_state=encode_workspace_state(document.workspace_state),
        ui_state=document.ui_state.to_dict(), measurements=encode_measurements(document.measurements),
        segment_selection=document.segment_selection, three_d_scene=document.three_d_scene.to_dict(),
        project_provenance=asdict(document.project_provenance), analyses=encode_archive(document.analyses))


def from_manifest(payload, arrays):
    expected = {'format', 'project_format_version', 'application_version', 'image_storage', 'sources',
                'series', 'masks', 'links', 'navigation', 'ui_state', 'measurements', 'segment_selection', 'three_d_scene',
                'project_provenance', 'analyses', 'vascular_annotations'}
    if (set(payload) - {'workspace_state'} != expected or payload['format'] != 'PiriView workspace'
            or payload['image_storage'] != 'references'):
        raise ValueError('Unsupported or incomplete workspace contents')
    sources = tuple(SourceReference(**x) for x in payload['sources'])
    if len({x.key for x in sources}) != len(sources):
        raise ValueError('Duplicate source identities')
    records = []
    for record in payload['series']:
        if set(record) != {'kind', 'descriptor', 'file_keys', 'fingerprint', 'calibration'}:
            raise ValueError('Invalid series record')
        d = dict(record['descriptor'])
        if record['kind'] == 'dicom':
            # A legacy source can share its UIDs with a different stored image.
            # Reject the entire open transaction before resolving any pixels.
            if d.pop('gsi_component', '') != '' or 'gsi_representation' in d:
                raise ValueError(
                    'Unsupported private image source. Open the original project in a compatible '
                    'version and export separate standard images and masks. Keep the original project '
                    'for measurements and associations. No source was substituted.')
            instances = []
            for item in d['instances']:
                item = dict(item)
                for key in ('image_position_patient', 'image_orientation_patient'):
                    if item[key] is not None:
                        item[key] = tuple(item[key])
                instances.append(DicomInstanceDescriptor(**item))
            d['instances'] = tuple(instances)
            descriptor = DicomSeriesDescriptor(**d)
        elif record['kind'] == 'file':
            d.update(kind=ImageKind(d['kind']), component=tuple(d['component']), notes=tuple(d['notes']))
            descriptor = FileSeriesDescriptor(**d)
        elif record['kind'] == 'fusion':
            d.update(pet_display=PetDisplay(**d['pet_display']), display=FusionDisplay(**d['display']))
            descriptor = FusionSeriesDescriptor(**d)
        else:
            raise ValueError('Unsupported series type')
        if (not isinstance(descriptor.dataset_id, str) or not descriptor.dataset_id
                or type(descriptor.image_count) is not int or descriptor.image_count < 1):
            raise ValueError('Invalid series identity or image count')
        keys, fingerprint = record['file_keys'], record['fingerprint']
        if (not isinstance(keys, list) or any(not isinstance(x, str) for x in keys)
                or fingerprint is not None and (not isinstance(fingerprint, str) or not re.fullmatch(r'[0-9a-f]{64}', fingerprint))):
            raise ValueError('Invalid series source references')
        calibration = record['calibration']
        if calibration is not None:
            if type(calibration) is not list:
                raise ValueError('Invalid calibration record')
            calibration = tuple(calibration)
            if calibration:
                from piriview.imaging.calibration import QuantitativeCalibration
                QuantitativeCalibration.from_record(calibration)
            if record['kind'] == 'fusion':
                raise ValueError('Fusion cannot own calibration')
        records.append(SeriesRecord(descriptor, tuple(keys), fingerprint, calibration))
    masks = []
    for i, item in enumerate(payload['masks']):
        expected_mask = {'segmentation_id', 'source_path', 'name', 'target_dataset_id', 'labels', 'association',
                         'opacity', 'associations', 'affine', 'created_by', 'prediction_provenance',
                         'geometry_provenance', 'member', 'shape', 'dtype', 'sha256'}
        if set(item) != expected_mask or item['member'] != f'masks/{i}.npy':
            raise ValueError('Invalid mask metadata')
        values = arrays[item['member']]
        if (list(values.shape) != item['shape'] or values.dtype.str != item['dtype']
                or array_hash(values) != item['sha256']):
            raise ValueError('Embedded mask does not match its metadata')
        affine = np.asarray(item['affine'], dtype=float)
        if (affine.shape != (4, 4) or not np.all(np.isfinite(affine))
                or not np.allclose(affine[3], [0, 0, 0, 1]) or abs(np.linalg.det(affine[:3, :3])) < 1e-12):
            raise ValueError('Invalid original mask affine')
        labels = []
        for label in item['labels']:
            if (set(label) != {'value', 'name', 'color', 'visible', 'locked', 'key_contours', 'created_by', 'origin', 'last_edited_by', 'label_id'} or type(label['value']) is not int
                    or label['value'] == 0 or not isinstance(label['name'], str) or type(label['visible']) is not bool or type(label['locked']) is not bool
                    or len(label['color']) != 3 or any(type(v) is not int or not 0 <= v <= 255 for v in label['color'])):
                raise ValueError('Invalid segment label')
            from piriview.segmentation.contours import KeyContour, validate_keys
            if not isinstance(label['key_contours'], list) or len(label['key_contours']) > 512:
                raise ValueError('Invalid key contour list')
            keys = tuple(KeyContour(**key) for key in label['key_contours'])
            validate_keys(keys, values.shape)
            labels.append(SegmentLabel(**{**label, 'color': tuple(label['color']), 'key_contours': keys,
                                          'created_by': attribution_from_dict(label['created_by']),
                                          'last_edited_by': None if label['last_edited_by'] is None else attribution_from_dict(label['last_edited_by'])}))
        actual = label_values(values)
        if (len(labels) > 4096 or len({x.value for x in labels}) != len(labels)
                or not actual <= {x.value for x in labels}):
            raise ValueError('Segment labels do not match embedded mask values')
        if (any(not isinstance(item[k], str) or not item[k] for k in ('segmentation_id', 'name', 'target_dataset_id', 'association'))
                or not item['segmentation_id'].startswith('seg:') or not isinstance(item['source_path'], str)
                or type(item['opacity']) not in (int, float) or not math.isfinite(item['opacity']) or not 0 <= item['opacity'] <= 1):
            raise ValueError('Invalid segmentation identity or display')
        associations = tuple(SegmentAssociation(**x) for x in item['associations'])
        values.flags.writeable = False
        affine.flags.writeable = False
        from piriview.core.prediction_provenance import PredictionProvenance
        provenance = (None if item['prediction_provenance'] is None
                      else PredictionProvenance.from_dict(item['prediction_provenance']))
        from piriview.ai.execution.provenance import validate_saved_prediction
        validate_saved_prediction(provenance, values, affine)
        from piriview.imaging.segmentation_geometry import GeometryRepairProvenance
        geometry_provenance = (None if item['geometry_provenance'] is None
                               else GeometryRepairProvenance.from_dict(item['geometry_provenance']))
        masks.append(LabelMap(item['segmentation_id'], item['source_path'], item['name'], values, affine,
            item['target_dataset_id'], tuple(labels), item['association'], item['opacity'], associations,
            attribution_from_dict(item['created_by']), provenance, geometry_provenance))
    if len({x.segmentation_id for x in masks}) != len(masks):
        raise ValueError('Duplicate segmentation identities')
    selection = payload['segment_selection']
    if selection is not None:
        if (not isinstance(selection, (list, tuple)) or len(selection) != 2 or not isinstance(selection[0], str)
                or type(selection[1]) is not int or not any(m.segmentation_id == selection[0] and
                    any(label.value == selection[1] for label in m.labels) for m in masks)):
            raise ValueError('Invalid selected segment')
        selection = tuple(selection)
    links = []
    for item in payload['links']:
        transform = item['transform']
        links.append(CoordinateLink(**{**item, 'transform': RigidTransform(
            tuple(transform['rotation']), tuple(transform['translation']))}))
    return ProjectDocument(sources=sources, series=tuple(records), masks=tuple(masks), links=tuple(links),
                           navigation=payload['navigation'], ui_state=WorkspacePresentation.from_dict(payload['ui_state']),
                           project_format_version=payload['project_format_version'],
                           measurements=decode_measurements(payload['measurements']), segment_selection=selection,
                           three_d_scene=SceneState.from_dict(payload['three_d_scene']),
                           project_provenance=project_provenance_from_dict(payload['project_provenance']),
                           analyses=decode_archive(payload['analyses']),
                           vascular_annotations=VascularAnnotations.from_dict(payload['vascular_annotations']),
                           workspace_state=decode_workspace_state(payload.get('workspace_state')))
