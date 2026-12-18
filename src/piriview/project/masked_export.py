"""Selected MASK result packages, independent of the transient creation dialog."""
from dataclasses import asdict, dataclass
from copy import deepcopy
from pathlib import Path
import json
import os
import tempfile
import zipfile

import numpy as np

from piriview.imaging.masked_results import is_masked_result
from piriview.imaging.masked_volume import affine
from piriview.core.cancellation import ComputationCancelled
from piriview.imaging.transforms import RigidTransform
from piriview.project.exporting import new_export_folder
from piriview.segmentation.exporting import export_labelmap


def check_cancelled(cancel):
    if cancel is not None and cancel.is_set():
        raise ComputationCancelled('Export cancelled; no package was published')


@dataclass(frozen=True)
class PackageImage:
    dataset_id: str
    values: np.ndarray
    affine: np.ndarray
    metadata: dict
    source_path: str


@dataclass(frozen=True)
class MaskedPackage:
    dataset_id: str
    name: str
    images: tuple[PackageImage,...]
    segmentation: object
    creation: dict
    mask_to_images: tuple[RigidTransform,...]
    fusion: object
    overlay_to_base: object


def capture_masked_package(imaging,segmentation,dataset_id):
    if not is_masked_result(imaging,dataset_id):
        raise ValueError('Select an available masked image or masked Fusion group')
    descriptor=imaging.series_by_id(dataset_id)
    fusion=imaging.fusion_descriptor(dataset_id)
    identities=(fusion.base_dataset_id,fusion.overlay_dataset_id) if fusion else (dataset_id,)
    images=[]
    for identity in identities:
        source=imaging.loaded_dataset(identity)
        m=deepcopy(source.masked_metadata)
        m.update(semantics=asdict(source.value_semantics),pet_units=asdict(source.pet_units),
            calibration=source.quantitative_calibration.record() if source.quantitative_calibration else None)
        images.append(PackageImage(identity,source.volume,affine(source),m,imaging.series_by_id(identity).source_path))
    creation=deepcopy(images[0].metadata.get('copied_segmentation'))
    if not creation:
        raise ValueError('This legacy result has no stored label copy. Recreate it, or use ordinary project image export.')
    current=next((m for m in segmentation.maps() if m.segmentation_id==creation['segmentation_id']),None)
    if current is not None:
        mappings=[]
        for identity in identities:
            mapping=segmentation.mapping(current,identity,imaging.image_coordinate_mapping)
            if mapping.transform is None:raise ValueError('The current segmentation has no approved alignment to this result')
            mappings.append(mapping.transform)
    else:
        mappings=[RigidTransform(**image.metadata['source_to_copied_mask']).inverse() for image in images]
    return MaskedPackage(dataset_id,descriptor.description,tuple(images),current,creation,tuple(mappings),
        fusion,imaging.coordinate_transform(identities[1],identities[0]) if fusion else None)


def _creation_mask(snapshot,cancel):
    import nibabel as nib
    from piriview.project.sources import hash_file
    from piriview.segmentation.models import LabelMap,SegmentLabel
    from piriview.core.provenance import attribution_from_dict
    record=snapshot.creation
    if record.get('file')!='segmentation.nii.gz':raise ValueError('Invalid creation snapshot reference')
    path=Path(snapshot.images[0].source_path).parent/record['file']
    if hash_file(path,cancel)!=record['sha256']:raise ValueError('The original segmentation snapshot is missing or changed')
    stored=nib.load(path)
    values=np.asanyarray(stored.dataobj).transpose(2,1,0)
    matrix=np.asarray(record['affine_lps'])
    if not np.array_equal(stored.affine,(np.diag([-1.,-1.,1.,1.])@matrix).astype(np.float32)):
        raise ValueError('Creation snapshot geometry changed')
    labels=tuple(SegmentLabel(**{**l,'color':tuple(l['color']),'key_contours':(),
        'created_by':attribution_from_dict(l['created_by'])}) for l in record['labels'])
    check_cancelled(cancel)
    return LabelMap(record['segmentation_id'],'',record['name'],values,matrix,'creation-coordinate-anchor',labels,
        'Original MASK creation snapshot',opacity=record['opacity'],created_by=attribution_from_dict(record['created_by']))


def _write_payload(snapshot,folder,cancel,validity,advanced,progress):
    import nibabel as nib
    from piriview.project.sources import hash_file
    images=[]
    for i,source in enumerate(snapshot.images):
        check_cancelled(cancel)
        name=('CT' if i==0 else 'Overlay') if snapshot.fusion else 'Image'
        filename=name+'.nii.gz'
        image=nib.Nifti2Image(source.values.transpose(2,1,0),np.diag([-1.,-1.,1.,1.])@source.affine)
        image.header.set_xyzt_units('mm')
        image.header.extensions.append(nib.nifti1.Nifti1Extension(6,json.dumps(source.metadata,allow_nan=False).encode()))
        nib.save(image,folder/filename)
        entry=dict(file=filename,dataset_id=source.dataset_id,source_dataset_id=source.metadata['source_id'],
            shape_zyx=source.values.shape,affine_lps_mm=source.affine.tolist(),frame_uid=source.metadata['frame_uid'],
            modality=source.metadata['modality'],semantics=source.metadata['semantics'],
            pet_units=source.metadata['pet_units'],calibration=source.metadata['calibration'],sha256=hash_file(folder/filename,cancel))
        if validity:
            check_cancelled(cancel)
            valid_values=np.empty(source.values.shape,dtype=np.uint8)
            for z in range(len(valid_values)):
                check_cancelled(cancel)
                np.isfinite(source.values[z],out=valid_values[z])
            valid=nib.Nifti2Image(valid_values.transpose(2,1,0),image.affine)
            valid.header.set_xyzt_units('mm');valid_name=name+'-validity.nii.gz'
            nib.save(valid,folder/valid_name);entry['validity_file']=valid_name;entry['validity_sha256']=hash_file(folder/valid_name,cancel)
        if advanced:entry['provenance']=source.metadata
        images.append(entry)
        progress((i+1)/(len(snapshot.images)+2),f'Exporting numerical layer {i+1}/{len(snapshot.images)}…')
    mask=snapshot.segmentation or _creation_mask(snapshot,cancel)
    check_cancelled(cancel)
    exported=export_labelmap(mask,folder/'Segmentation.nii.gz')
    # Standard is volumes plus one manifest; fold the ordinary label sidecar into
    # that manifest. Advanced keeps the sidecar and complete available provenance.
    label_metadata=json.loads(exported.companion_paths[0].read_text(encoding='utf-8'))
    if not advanced:
        for path in exported.companion_paths:path.unlink()
    manifest=dict(format='PiriView masked result package',schema_version=1,
        selected_dataset_id=snapshot.dataset_id,name=snapshot.name,
        validity='Finite samples are valid, including zero. NaN denotes excluded or unavailable samples.',
        images=images,segmentation=dict(file='Segmentation.nii.gz',segmentation_id=mask.segmentation_id,
            state='current snapshot' if snapshot.segmentation is not None else 'original creation snapshot',
            anchor_dataset_id=mask.target_dataset_id if snapshot.segmentation is not None else None,
            name=mask.name,affine_lps_mm=mask.affine.tolist(),shape_zyx=mask.values.shape,opacity=mask.opacity,
            labels=[dict(value=l.value,label_id=l.label_id,name=l.name,color=l.color,visible=l.visible,locked=l.locked) for l in mask.labels],
            mask_to_images={image.dataset_id:asdict(mapping) for image,mapping in zip(snapshot.images,snapshot.mask_to_images)},
            sha256=hash_file(exported.path,cancel)),
        mask_applied=dict(original_segmentation_id=snapshot.images[0].metadata['segmentation_id'],
            selected_source_labels=snapshot.images[0].metadata['labels'],
            creation_segmentation_id=snapshot.creation['segmentation_id'],
            creation_segmentation_sha256=snapshot.creation['sha256'],crop=snapshot.images[0].metadata['crop']),
        fusion=None if snapshot.fusion is None else dict(recipe=asdict(snapshot.fusion),overlay_to_base=asdict(snapshot.overlay_to_base)))
    if advanced:
        manifest['creation_snapshot_provenance']=snapshot.creation
        manifest['segmentation']['labels']= [asdict(l) for l in mask.labels]
        manifest['segmentation']['label_metadata']=label_metadata
        manifest['segmentation']['association']=mask.association
        manifest['segmentation']['created_by']=asdict(mask.created_by)
        manifest['segmentation']['image_associations']=[asdict(a) for a in mask.image_associations]
        manifest['segmentation']['geometry_provenance']=asdict(mask.geometry_provenance) if mask.geometry_provenance else None
        manifest['segmentation']['prediction_provenance']=asdict(mask.prediction_provenance) if mask.prediction_provenance else None
    (folder/'manifest.json').write_text(json.dumps(manifest,indent=2,ensure_ascii=False,allow_nan=False),encoding='utf-8')
    check_cancelled(cancel)
    progress(.75,'Packaging numerical images and segmentation…')


def export_masked_package(snapshot,destination,cancel,*,advanced=False,validity=False,unpacked=False,progress=lambda *args:None):
    """Atomic new outputs only; checks cancellation at bounded copy/IO boundaries."""
    destination=Path(destination).expanduser().absolute()
    if (validity or unpacked) and not advanced:raise ValueError('Validity maps and unpacked folders require Advanced export')
    if unpacked:
        with new_export_folder(destination) as stage:_write_payload(snapshot,stage,cancel,validity,advanced,progress)
        return destination
    if destination.suffix.lower()!='.zip':raise ValueError('Choose a ZIP filename')
    if destination.exists() or destination.is_symlink():raise FileExistsError('Choose a new ZIP filename; existing files are never replaced')
    temporary=None
    try:
        with tempfile.TemporaryDirectory(prefix='.piriview-package-',dir=destination.parent) as directory:
            stage=Path(directory)
            _write_payload(snapshot,stage,cancel,validity,advanced,progress)
            descriptor,name=tempfile.mkstemp(prefix='.piriview-package-',suffix='.tmp',dir=destination.parent)
            os.close(descriptor);temporary=Path(name)
            with zipfile.ZipFile(temporary,'w',allowZip64=True) as package:
                for path in sorted(stage.iterdir()):
                    check_cancelled(cancel)
                    with path.open('rb') as source,package.open(path.name,'w',force_zip64=True) as target:
                        for block in iter(lambda:source.read(1024*1024),b''):
                            check_cancelled(cancel);target.write(block)
            check_cancelled(cancel)
            if os.name=='nt':os.rename(temporary,destination) # Windows fails if destination appeared.
            else:os.link(temporary,destination) # Atomic no-replace publication on POSIX.
        return destination
    finally:
        if temporary is not None:temporary.unlink(missing_ok=True)
