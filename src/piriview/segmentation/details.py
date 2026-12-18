"""Read-only details for one selected label, never inferred from its neighbours."""
from dataclasses import asdict


def segment_details(item, label):
    if label not in item.labels:
        raise ValueError('The selected segment no longer belongs to this segmentation')
    prediction = item.prediction_provenance if label.origin == 'ai_prediction' else None
    evidence = None if prediction is None else prediction.to_dict()
    if evidence is not None:
        # Whole-mask editing metadata also tracks neighbouring labels. Display only
        # the selected label's editor; immutable run evidence stays unchanged.
        evidence['last_edited_by'] = None if label.last_edited_by is None else asdict(label.last_edited_by)
    return {
        'segment': {'value': label.value, 'name': label.name, 'origin': label.origin,
                    'created_by': asdict(label.created_by),
                    'last_edited_by': None if label.last_edited_by is None else asdict(label.last_edited_by)},
        'source_id': item.target_dataset_id,
        'grid_shape_zyx': list(item.values.shape),
        'prediction': evidence,
        'legacy_note': ('This older project recorded prediction history only for the containing labelmap. '
                        'The origin of this individual segment was not recorded.'
                        if label.origin == 'unknown' and item.prediction_provenance is not None else None),
    }
