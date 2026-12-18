"""Strict temporary package between the main viewer and its renderer child."""
import json
from pathlib import Path
import numpy as np

from piriview.three_d.models import SceneData, SceneFusion, SceneImage, SceneLabel, SceneState


def _array(path, values, *, cancel=None, progress=None):
    temporary = path.with_suffix(path.suffix + ".tmp")
    values = np.asarray(values)
    if values.dtype.hasobject:
        raise ValueError('3D snapshots require numeric arrays')
    rows = max(1, (8 * 1024**2) // max(1, values[0].nbytes))
    with temporary.open("wb") as stream:
        header = dict(descr=np.lib.format.dtype_to_descr(values.dtype), fortran_order=False, shape=values.shape)
        np.lib.format.write_array_header_2_0(stream, header)
        for first in range(0, len(values), rows):
            if cancel is not None and cancel.is_set():
                raise ValueError('3D snapshot cancelled')
            part = np.ascontiguousarray(values[first:first+rows])
            stream.write(memoryview(part).cast('B'))
            if progress:
                progress(min(first+rows,len(values))/len(values), f'Preparing 3D snapshot · {path.stem}')
    temporary.replace(path)


def write_scene(directory, scene, *, cancel=None, progress=None):
    from functools import partial
    write = partial(_array, cancel=cancel, progress=progress)
    if not isinstance(scene, SceneData):
        raise TypeError("Expected an immutable 3D scene snapshot")
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    write(directory / "mask.npy", scene.mask_values)
    write(directory / "mask_affine.npy", scene.mask_affine)
    has_image = scene.image_values is not None
    if has_image != (scene.image_affine is not None and scene.image_dataset_id is not None):
        raise ValueError("A temporary 3D image needs values, geometry and identity")
    if has_image:
        write(directory / "image.npy", scene.image_values)
        write(directory / "image_affine.npy", scene.image_affine)
    manifest = dict(format="PiriView temporary 3D scene", version=9, name=scene.name,
        state=scene.state.to_dict(), labels=[dict(value=x.value, name=x.name, color=list(x.color)) for x in scene.labels],
        has_image=has_image, image_dataset_id=scene.image_dataset_id, image_name=scene.image_name,
        window_center=scene.window_center, window_width=scene.window_width)
    manifest['images'] = []
    for index, image in enumerate(scene.images):
        manifest['images'].append(dict(dataset_id=image.dataset_id, name=image.name,
                                      window_center=image.window_center, window_width=image.window_width,
                                      units=image.units))
        if image.dataset_id != scene.image_dataset_id:
            write(directory / f'source-{index}.npy', image.values)
            write(directory / f'source-{index}-affine.npy', image.affine)
    manifest['fusions'] = []
    for index, fusion in enumerate(scene.available_fusions):
        manifest['fusions'].append(dict(fusion_id=fusion.fusion_id, name=fusion.name,
            base_id=fusion.base_id, pet_id=fusion.pet.dataset_id, pet_name=fusion.pet.name,
            units=fusion.units, minimum=fusion.minimum, maximum=fusion.maximum, colormap=fusion.colormap))
        write(directory / f'pet-{index}.npy', fusion.pet.values)
        write(directory / f'pet-{index}-affine.npy', fusion.pet.affine)
    temporary = directory / "scene.tmp"
    temporary.write_text(json.dumps(manifest), encoding="utf-8")
    temporary.replace(directory / "scene.json")


def _load_array(path, source, *, mapped=False):
    try:
        values = np.load(path, allow_pickle=False, mmap_mode='r' if mapped else None)
        if not isinstance(values, np.ndarray):
            values.close()
            raise ValueError('expected a single NumPy array')
        return values
    except (ValueError, OSError, EOFError) as error:
        raise ValueError(f'{source}: cannot read {path.name}: {error}') from error


def _validate_grid(values, affine, source, *, labels=None):
    if values.ndim != 3 or 0 in values.shape:
        raise ValueError(f'{source}: expected a nonempty 3D grid, got {values.shape}')
    if (affine.shape != (4, 4) or affine.dtype.kind not in 'iuf'
            or not np.isfinite(affine).all() or not np.allclose(affine[3], (0, 0, 0, 1))
            or abs(np.linalg.det(affine[:3, :3].astype(np.float64))) < 1e-12):
        raise ValueError(f'{source}: invalid spatial affine')
    if labels is not None:
        if values.dtype.kind not in 'iu':
            raise ValueError(f'{source}: segmentation labelmap requires integers, got {values.dtype}')
        for plane in values:
            if not set(np.unique(plane)) <= labels:
                raise ValueError(f'{source}: temporary mask contains an undeclared label')
    elif values.dtype.kind not in 'iu' and not (values.dtype.kind == 'f' and values.itemsize in (4, 8)):
        raise ValueError(f'{source}: unsupported scalar dtype {values.dtype}')
    elif values.dtype.kind == 'f' and any(np.isinf(plane).any() for plane in values):
        raise ValueError(f'{source}: infinite scalar sample; only NaN denotes missing coverage')


def read_scene(directory):
    directory = Path(directory)
    payload = json.loads((directory / "scene.json").read_text(encoding="utf-8"))
    if set(payload) != {"format", "version", "name", "state", "labels", "has_image", "image_dataset_id", "image_name", "window_center", "window_width", "images", "fusions"}:
        raise ValueError("Invalid temporary 3D scene metadata")
    if payload["format"] != "PiriView temporary 3D scene" or payload["version"] != 9:
        raise ValueError("Unsupported temporary 3D scene")
    state = SceneState.from_dict(payload["state"])
    labels = []
    for item in payload["labels"]:
        if set(item) != {"value", "name", "color"}:
            raise ValueError("Invalid temporary segment metadata")
        labels.append(SceneLabel(item["value"], item["name"], tuple(item["color"])))
    mask_source = f"Segmentation {state.segmentation_id}"
    mask = _load_array(directory / "mask.npy", mask_source, mapped=True)
    affine = _load_array(directory / "mask_affine.npy", mask_source)
    image = image_affine = None
    if type(payload["has_image"]) is not bool:
        raise ValueError("Invalid temporary 3D image presence flag")
    if payload["has_image"]:
        source = f"Image {payload['image_dataset_id']}"
        image = _load_array(directory / "image.npy", source, mapped=True)
        image_affine = _load_array(directory / "image_affine.npy", source)
    images = []
    if not isinstance(payload['images'], list):
        raise ValueError('Invalid temporary 3D image choices')
    for index, item in enumerate(payload['images']):
        if (not isinstance(item, dict) or set(item) != {'dataset_id', 'name', 'window_center', 'window_width', 'units'}
                or not isinstance(item['dataset_id'], str) or not item['dataset_id']
                or not isinstance(item['name'], str)
                or not isinstance(item['units'], str) or not item['units']
                or type(item['window_center']) not in (int, float) or not np.isfinite(item['window_center'])
                or type(item['window_width']) not in (int, float) or not np.isfinite(item['window_width'])
                or item['window_width'] <= 0):
            raise ValueError('Invalid temporary 3D image choice')
        primary = item['dataset_id'] == payload['image_dataset_id']
        source = f"Image {item['dataset_id']}"
        values = image if primary else _load_array(directory / f'source-{index}.npy', source, mapped=True)
        matrix = image_affine if primary else _load_array(directory / f'source-{index}-affine.npy', source)
        if primary and (item['window_center'], item['window_width'], item['name']) != (payload['window_center'], payload['window_width'], payload['image_name']):
            raise ValueError('Inconsistent temporary primary image metadata')
        images.append(SceneImage(item['dataset_id'], item['name'], values, matrix,
                                 item['window_center'], item['window_width'], item['units']))
    image_ids = [source.dataset_id for source in images]
    if len(set(image_ids)) != len(image_ids) or bool(images) != bool(payload['has_image']) or (images and payload['image_dataset_id'] not in image_ids):
        raise ValueError('Invalid temporary 3D image identities')
    fusions = []
    if not isinstance(payload['fusions'], list):
        raise ValueError('Invalid temporary fusion choices')
    for index, item in enumerate(payload['fusions']):
        from piriview.core.display import PetDisplay
        if (not isinstance(item, dict) or set(item) != {'fusion_id', 'name', 'base_id', 'pet_id', 'pet_name', 'units', 'minimum', 'maximum', 'colormap'}
                or any(not isinstance(item[k], str) or not item[k] for k in ('fusion_id', 'name', 'base_id', 'pet_id', 'pet_name', 'units'))
                or not item['fusion_id'].startswith('fusion:') or item['base_id'] not in image_ids
                or item['pet_id'] == item['base_id']):
            raise ValueError('Invalid temporary fusion metadata')
        PetDisplay(item['minimum'], item['maximum'], item['colormap'])
        source = f"Fusion {item['fusion_id']} overlay {item['pet_id']}"
        values = _load_array(directory / f'pet-{index}.npy', source, mapped=True)
        matrix = _load_array(directory / f'pet-{index}-affine.npy', source)
        fusions.append(SceneFusion(item['fusion_id'], item['name'], item['base_id'],
            SceneImage(item['pet_id'], item['pet_name'], values, matrix), item['units'],
            item['minimum'], item['maximum'], item['colormap']))
    if len({f.fusion_id for f in fusions}) != len(fusions):
        raise ValueError('Duplicate temporary fusion identity')
    label_ids = {label.value for label in labels}
    if len(label_ids) != len(labels):
        raise ValueError('Duplicate temporary segmentation label')
    _validate_grid(mask, affine, mask_source, labels=label_ids | {0})
    for source in images:
        _validate_grid(source.values, source.affine, f'Image {source.dataset_id}')
    for fusion in fusions:
        _validate_grid(fusion.pet.values, fusion.pet.affine, f'Fusion {fusion.fusion_id} overlay {fusion.pet.dataset_id}')
    if not set(state.visible_labels) <= {x.value for x in labels}:
        raise ValueError("Temporary 3D selection contains an unknown label")
    if not {value for value, _ in state.label_opacities} <= {x.value for x in labels}:
        raise ValueError("Temporary 3D opacity contains an unknown label")
    image_id = payload["image_dataset_id"]
    if (image_id is None) != (not payload["has_image"]) or image_id is not None and (not isinstance(image_id, str) or not image_id):
        raise ValueError("Invalid temporary 3D image identity")
    if state.cut_mode == 'image' and state.cut_dataset_id != image_id:
        raise ValueError("Temporary 3D plane source does not match its image")
    if (state.volume_visible or state.crop_enabled) and image is None:
        raise ValueError("Temporary CT display needs an image source")
    shape = image.shape if state.cut_mode == 'image' else mask.shape
    if state.cut_index >= dict(zip(('axial', 'coronal', 'sagittal'), shape))[state.cut_orientation]:
        raise ValueError("Temporary 3D plane is outside its source")
    if (not np.isfinite(payload['window_center']) or not np.isfinite(payload['window_width'])
            or payload['window_width'] <= 0):
        raise ValueError("Invalid temporary image window")
    scene = SceneData(state, str(payload["name"]), mask, affine, tuple(labels), image, image_affine,
        image_id, str(payload["image_name"]), float(payload["window_center"]), float(payload["window_width"]), tuple(images), tuple(fusions))
    scene.fusion_for_state(state)
    scene.heatmap_for_state(state)
    return scene
