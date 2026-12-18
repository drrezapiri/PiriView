"""Explicit migrations; the old internal skeleton was not a restorable workspace."""
from copy import deepcopy
import hashlib
import json

CURRENT_PROJECT_FORMAT_VERSION = 46


def migrate_project_dict(payload):
    if not isinstance(payload, dict) or type(payload.get("project_format_version")) is not int:
        raise ValueError("Invalid project format version")
    version = payload["project_format_version"]
    if version < 46:
        payload = deepcopy(payload)
        if payload.get("workspace_state") is not None:
            raise ValueError("Named workspace state requires project format 46")
        payload.pop("workspace_state", None)
    if version < 40:
        payload = deepcopy(payload)
        # Earlier formats cannot attest to domain ownership, visibility or an
        # arbitrary derived-plane view. Ignore inert new defaults in fixtures;
        # never invent vascular measurements when opening an older project.
        def legacy_view(view):
            if isinstance(view, dict):
                if view.get('plane') is not None:raise ValueError('Unsupported legacy derived measurement plane')
                view.pop('plane', None)
        records=payload.get('measurements', [])
        for item in records if isinstance(records,list) else []:
            if not isinstance(item, dict):continue
            item.pop('association', None);item.pop('visible', None)
            legacy_view(item.get('view'))
            analysis=item.get('analysis')
            if isinstance(analysis, dict):
                legacy_view(analysis.get('view'))
                additions=analysis.get('additions', [])
                for addition in additions if isinstance(additions,list) else []:
                    if isinstance(addition, dict):legacy_view(addition.get('view'))
    if version < 26:
        payload = deepcopy(payload)
        # Legacy formats cannot attest to statistics history. Tolerate inert
        # empty fields only (also used by historical migration fixtures).
        if payload.get('analyses') not in (None, {'schema_version': '1.0', 'records': [], 'presets': []},
                {'schema_version': '2.0', 'records': [], 'presets': [], 'keep_previous_versions': False},
                {'schema_version': '4.0', 'records': [], 'presets': [], 'keep_previous_versions': False},
                {'schema_version': '5.0', 'records': [], 'presets': [], 'keep_previous_versions': False},
                {'schema_version': '6.0', 'records': [], 'presets': [], 'keep_previous_versions': False},
                {'schema_version': '7.0', 'records': [], 'presets': [], 'keep_previous_versions': False},
                {'schema_version': '8.0', 'records': [], 'presets': [], 'keep_previous_versions': False}):
            raise ValueError('Unexpected analyses in legacy project')
        payload.pop('analyses', None)
        payload.get('ui_state', {}).pop('palette_width', None)
    if version < 15:
        # Authorship did not exist before format 15. Strip injected/leftover
        # creator keys before validating the historical schema; never trust a
        # current-format attribution attached to a payload claiming to be old.
        payload = deepcopy(payload)
        payload.pop('project_provenance', None)
        for mask in payload.get('masks', []):
            if isinstance(mask, dict):
                mask.pop('created_by', None)
                for label in mask.get('labels', []):
                    if isinstance(label, dict):
                        label.pop('created_by', None)
        for item in payload.get('measurements', []):
            if isinstance(item, dict):
                item.pop('created_by', None)
    if version == 1:
        raise ValueError("The version 1 internal skeleton lacks source identities and embedded masks. "
                         "Reopen the original images and segmentations and save a new workspace.")
    if version == 2:
        # Version 2 had native planes only. Absence of an oblique definition
        # preserves all existing navigation and display state without guessing.
        payload = deepcopy(payload)
        payload["project_format_version"] = 3
        version = 3
    if version == 3:
        if payload.get("measurements") != [] or payload.get("ui_state", {}).get("tool") in ("distance", "measure_select", "circle", "ellipse", "polygon", "freehand"):
            raise ValueError("Legacy project contains unsupported measurement state")
        payload = deepcopy(payload)
        payload["project_format_version"] = 4
        version = 4
    if version == 4:
        payload = deepcopy(payload)
        if not isinstance(payload.get("measurements"), list):
            raise ValueError("Invalid legacy measurement list")
        for item in payload["measurements"]:
            if (not isinstance(item, dict) or set(item) != {"kind", "annotation_id", "source_id", "name", "plane", "points"}
                    or item["kind"] != "distance"):
                raise ValueError("Unsupported legacy measurement record")
            item.update(label_position=None, note="", view=None)
        payload["project_format_version"] = 5
        version = 5
    if version == 5:
        payload = deepcopy(payload)
        if (not isinstance(payload.get("measurements"), list)
                or payload.get("ui_state", {}).get("tool") in ("circle", "ellipse", "polygon", "freehand")):
            raise ValueError("Unsupported legacy ROI state")
        for item in payload["measurements"]:
            if (not isinstance(item, dict) or set(item) != {"kind", "annotation_id", "source_id", "name", "plane", "points", "label_position", "note", "view"}
                    or item["kind"] != "distance"):
                raise ValueError("Unsupported legacy measurement record")
            if item["view"] is not None:
                if not isinstance(item["view"], dict) or set(item["view"]) != {"orientation", "slice_index", "oblique"}:
                    raise ValueError("Unsupported legacy measurement view")
                # Old rulers were only created on Slab Off; W/L is unknown.
                item["view"]["display"] = None
        payload["project_format_version"] = 6
        version = 6
    if version == 6:
        payload = deepcopy(payload)
        if not isinstance(payload.get("measurements"), list) or payload.get("ui_state", {}).get("tool") in ("magnetic", "smart"):
            raise ValueError("Unsupported legacy assisted ROI state")
        for item in payload["measurements"]:
            if (not isinstance(item, dict) or set(item) != {"kind", "annotation_id", "source_id", "name", "plane", "points", "label_position", "note", "view"}
                    or item["kind"] not in ("distance", "circle", "ellipse", "polygon", "freehand")):
                raise ValueError("Unsupported legacy measurement record")
            item["analysis"] = None
        payload["project_format_version"] = 7
        version = 7
    if version == 7:
        payload = deepcopy(payload)
        if not isinstance(payload.get("measurements"), list):
            raise ValueError("Invalid legacy measurement list")
        for item in payload["measurements"]:
            if not isinstance(item, dict) or "extra_contours" in item:
                raise ValueError("Unsupported legacy measurement record")
            item["extra_contours"] = []
            views = [item.get("view")]
            if item.get("analysis") is not None:
                analysis = item["analysis"]
                if not isinstance(analysis, dict) or "additions" in analysis:
                    raise ValueError("Invalid legacy ROI analysis")
                analysis["additions"] = []
                views.append(analysis.get("view"))
            for view in views:
                if view is not None:
                    if not isinstance(view, dict) or "fusion" in view:
                        raise ValueError("Invalid legacy measurement view")
                    # The exact fusion identity was not recorded in old projects.
                    view["fusion"] = None
        payload["project_format_version"] = 8
        version = 8
    if version == 8:
        # Existing records keep their exact fields; version 9 adds text/arrow
        # kinds and toolbar intentions, never reinterpreting an older kind.
        if (not isinstance(payload.get("measurements"), list) or
                any(not isinstance(item, dict) or item.get("kind") not in
                    ("distance", "circle", "ellipse", "polygon", "freehand", "magnetic", "smart") for item in payload["measurements"]) or
                payload.get("ui_state", {}).get("tool") in ("text", "arrow")):
            raise ValueError("Unsupported legacy annotation state")
        payload = deepcopy(payload)
        payload["project_format_version"] = 9
        version = 9
    if version == 9:
        payload = deepcopy(payload)
        if 'segment_selection' in payload:
            raise ValueError('Unsupported legacy segmentation selection')
        for mask in payload.get('masks', []):
            for label in mask.get('labels', []):
                if 'locked' in label:
                    raise ValueError('Unsupported legacy segment lock')
                label['locked'] = False
        payload['segment_selection'] = None
        payload['project_format_version'] = 10
        version = 10
    if version == 10:
        payload = deepcopy(payload)
        if 'three_d_scene' in payload:
            raise ValueError('Unsupported legacy 3D scene state')
        from piriview.three_d.models import SceneState
        payload['three_d_scene'] = {k: v for k, v in SceneState().to_dict().items()
                                   if k in LEGACY_SCENE_KEYS}
        payload['project_format_version'] = 11
        version = 11
    if version == 11:
        payload = deepcopy(payload)
        scene = payload.get('three_d_scene')
        if not isinstance(scene, dict) or set(scene) != LEGACY_SCENE_KEYS:
            raise ValueError('Invalid version-11 3D scene')
        # Preserve the old uncut, full rectangular plane appearance.
        scene.update(clip_enabled=False, keep_positive=True, cap_mode='full',
                     window_center=None, window_width=None, surface_opacity=1.0, label_opacities=[])
        payload['project_format_version'] = 12
        version = 12
    if version == 12:
        payload = deepcopy(payload)
        scene = payload.get('three_d_scene')
        if not isinstance(scene, dict) or set(scene) != VERSION_12_SCENE_KEYS:
            raise ValueError('Invalid version-12 3D scene')
        # Volume rendering did not exist in format 12. Keep the exact old
        # cutaway/surface appearance and add inert, editable display defaults.
        scene.update(volume_visible=False, volume_preset='soft_tissue',
                     volume_opacity=.35, volume_quality='balanced')
        payload['project_format_version'] = 13
        version = 13
    if version == 13:
        payload = deepcopy(payload)
        for mask in payload.get('masks', []):
            for label in mask.get('labels', []):
                if 'key_contours' in label:
                    raise ValueError('Unexpected key contours in version-13 project')
                label['key_contours'] = []
        payload['project_format_version'] = 14
        version = 14
    if version == 14:
        payload = deepcopy(payload)
        masks, measurements = payload.get('masks', []), payload.get('measurements')
        if not isinstance(masks, list) or not isinstance(measurements, list):
            raise ValueError('Invalid version-14 authorship targets')
        identity = hashlib.sha256(json.dumps(
            payload, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
        ).encode('utf-8')).hexdigest()
        legacy = {'user_id': 'legacy-unknown', 'username': 'Unknown user',
                  'recorded_at': '', 'origin': 'legacy'}
        payload['project_provenance'] = {
            'project_id': 'legacy:' + identity,
            'created_by': dict(legacy), 'last_saved_by': dict(legacy),
        }
        for mask in masks:
            if not isinstance(mask, dict) or not isinstance(mask.get('labels'), list):
                raise ValueError('Invalid version-14 segmentation metadata')
            mask['created_by'] = dict(legacy)
            for label in mask['labels']:
                if not isinstance(label, dict):
                    raise ValueError('Invalid version-14 segment metadata')
                label['created_by'] = dict(legacy)
        for item in measurements:
            if not isinstance(item, dict):
                raise ValueError('Invalid version-14 measurement metadata')
            item['created_by'] = dict(legacy)
        payload['project_format_version'] = 15
        version = 15
    if version == 15:
        payload = deepcopy(payload)
        scene = payload.get('three_d_scene')
        if not isinstance(scene, dict) or set(scene) != VERSION_15_SCENE_KEYS:
            raise ValueError('Invalid version-15 3D scene')
        scene.update(volume_mode='composite', projection_center=50., projection_width=400.,
                     crop_enabled=False, crop_box_visible=True, crop_bounds=[0., 1., 0., 1., 0., 1.])
        payload['project_format_version'] = 16
        version = 16
    if version == 16:
        payload = deepcopy(payload)
        scene = payload.get('three_d_scene')
        if not isinstance(scene, dict) or set(scene) != VERSION_16_SCENE_KEYS:
            raise ValueError('Invalid version-16 3D scene')
        scene.update(cut_oblique=False, cut_tilt=[0., 0.], cut_offset=0.)
        payload['project_format_version'] = 17
        version = 17
    if version == 17:
        payload = deepcopy(payload)
        scene = payload.get('three_d_scene')
        if not isinstance(scene, dict) or set(scene) != VERSION_17_SCENE_KEYS:
            raise ValueError('Invalid version-17 3D scene')
        scene.update(fusion_id=None, pet_visible=False, pet_minimum=0., pet_maximum=8.,
                     pet_colormap='Hot', pet_opacity=.5, pet_mode='composite', pet_plane=True, cut_handles=False)
        payload['project_format_version'] = 18
        version = 18
    if version == 18:
        payload = deepcopy(payload)
        scene = payload.get('three_d_scene')
        if not isinstance(scene, dict) or set(scene) != VERSION_18_SCENE_KEYS:
            raise ValueError('Invalid version-18 3D scene')
        scene.update(surface_smoothing='off', surface_decimation=0., heatmap_source_id=None,
                     heatmap_minimum=0., heatmap_maximum=1., heatmap_colormap='Rainbow',
                     heatmap_legend=True)
        payload['project_format_version'] = 19
        version = 19
    if version == 19:
        payload = deepcopy(payload)
        scene = payload.get('three_d_scene')
        if not isinstance(scene, dict) or set(scene) != VERSION_19_SCENE_KEYS:
            raise ValueError('Invalid version-19 3D scene')
        scene.update(heatmap_mode='surface', heatmap_opacity=.35, heatmap_curve='linear')
        payload['project_format_version'] = 20
        version = 20
    if version == 20:
        payload = deepcopy(payload)
        scene = payload.get('three_d_scene')
        if not isinstance(scene, dict) or set(scene) != VERSION_20_SCENE_KEYS:
            raise ValueError('Invalid version-20 3D scene')
        scene['heatmap_opacity_points'] = ([[0., 1.], [1., 1.]]
                                             if scene.get('heatmap_curve') == 'uniform'
                                             else [[0., 0.], [1., 1.]])
        payload['project_format_version'] = 21
        version = 21
    if version == 21:
        payload = deepcopy(payload)
        for mask in payload.get('masks', []):
            # Historical projects cannot assert new-format AI origin evidence.
            mask['prediction_provenance'] = None
        payload['project_format_version'] = 22
        version = 22
    if version == 22:
        payload = deepcopy(payload)
        for mask in payload.get('masks', []):
            for label in mask.get('labels', []):
                # Group history cannot establish which individual labels were AI-created.
                label['origin'] = 'unknown'
                label['last_edited_by'] = None
        payload['project_format_version'] = 23
        version = 23
    if version == 23:
        payload = deepcopy(payload)
        for mask in payload.get('masks', []):
            # Historical projects retain their effective mask grid but cannot
            # claim a reviewed source-geometry assessment retroactively.
            mask['geometry_provenance'] = None
        payload['project_format_version'] = 24
        version = 24
    if version == 24:
        payload = deepcopy(payload)
        for mask in payload.get('masks', []):
            provenance = mask.get('geometry_provenance')
            if provenance is None:
                continue
            if not isinstance(provenance, dict):
                raise ValueError('Invalid version-24 geometry provenance')
            provenance.update(
                effective_shape=list(provenance.get('original_shape', [])),
                applied_permutation=['X', 'Y', 'Z'],
                candidates_considered=[],
                selected_transform=('geom-a-legacy' if provenance.get('automatic') else None),
                decision=('automatic' if provenance.get('automatic') else 'none'),
                review_context=None,
            )
        payload['project_format_version'] = 25
        version = 25
    if version == 25:
        payload = deepcopy(payload)
        payload['analyses'] = {'schema_version': '1.0', 'records': [], 'presets': []}
        if 'ui_state' in payload:
            payload['ui_state']['palette_width'] = 300
        payload['project_format_version'] = 26
        version = 26
    if version == 26:
        payload = deepcopy(payload)
        archive = payload.get('analyses')
        if not isinstance(archive, dict) or archive.get('schema_version') != '1.0':
            raise ValueError('Invalid format-26 statistics archive')
        archive['schema_version'] = '2.0'
        archive['keep_previous_versions'] = False
        for preset in archive.get('presets', []):
            preset.update(include_distribution=False, histogram_bins=64, histogram_normalization='count')
        payload['project_format_version'] = 27
        version = 27
    if version == 27:
        payload = deepcopy(payload)
        archive = payload.get('analyses')
        if not isinstance(archive, dict) or archive.get('schema_version') != '2.0':
            raise ValueError('Invalid format-27 statistics archive')
        archive['schema_version'] = '3.0'
        for preset in archive.get('presets', []):
            preset['metric_ids'] = None  # preserves the exact historical pack
        for record in archive.get('records', []):
            record['collection_key'] = None
        payload['project_format_version'] = 28
        version = 28
    if version == 28:
        payload = deepcopy(payload)
        archive = payload.get('analyses')
        if not isinstance(archive, dict) or archive.get('schema_version') != '3.0':
            raise ValueError('Invalid format-28 statistics archive')
        archive['schema_version'] = '4.0'
        payload['project_format_version'] = 29
        version = 29
    if version == 29:
        payload = deepcopy(payload)
        archive = payload.get('analyses')
        if not isinstance(archive, dict) or archive.get('schema_version') != '4.0':
            raise ValueError('Invalid format-29 statistics archive')
        archive['schema_version'] = '5.0'
        for preset in archive.get('presets', []):
            preset['clinical_options'] = None
        for record in payload.get('series', []):
            record['calibration'] = None
        payload['project_format_version'] = 30
        version = 30
    if version == 30:
        payload = deepcopy(payload)
        archive = payload.get('analyses')
        if not isinstance(archive, dict) or archive.get('schema_version') != '5.0':
            raise ValueError('Invalid format-30 statistics archive')
        archive['schema_version'] = '6.0'
        payload['project_format_version'] = 31
        version = 31
    if version == 31:
        payload = deepcopy(payload)
        archive = payload.get('analyses')
        if not isinstance(archive, dict) or archive.get('schema_version') != '6.0':
            raise ValueError('Invalid format-31 statistics archive')
        archive['schema_version'] = '7.0'
        payload['project_format_version'] = 32
        version = 32
    if version == 32:
        payload = deepcopy(payload)
        archive = payload.get('analyses')
        if not isinstance(archive, dict) or archive.get('schema_version') != '7.0':
            raise ValueError('Invalid format-32 statistics archive')
        archive['schema_version'] = '8.0'
        payload['project_format_version'] = 33
        version = 33
    if version == 33:
        payload = deepcopy(payload)
        old = payload.get('vascular_annotations')
        if old is not None and (not isinstance(old, dict) or old.get('paths')):
            raise ValueError('Unexpected vascular data in legacy project')
        payload['vascular_annotations'] = {
            'schema_version': 1, 'case_id': payload['project_provenance']['project_id'], 'paths': []}
        payload['project_format_version'] = 34
        version = 34
    if version == 34:
        payload=deepcopy(payload)
        vascular=payload.get('vascular_annotations',{})
        if vascular.get('schema_version')==1 and set(vascular)=={'schema_version','case_id','paths'}:
            payload['vascular_annotations']={**vascular,'schema_version':2,'views':[]}
        payload['project_format_version']=35
        version=35
    if version == 35:
        payload=deepcopy(payload)
        from piriview.vascular.models import VascularAnnotations
        payload['vascular_annotations']=VascularAnnotations.from_dict(payload['vascular_annotations']).to_dict()
        payload['project_format_version']=36
        version=36
    if version == 36:
        payload=deepcopy(payload)
        from piriview.vascular.models import VascularAnnotations
        payload['vascular_annotations']=VascularAnnotations.from_dict(payload['vascular_annotations']).to_dict()
        payload['project_format_version']=37
        version=37
    if version == 37:
        payload=deepcopy(payload)
        from piriview.vascular.models import VascularAnnotations
        payload['vascular_annotations']=VascularAnnotations.from_dict(payload['vascular_annotations']).to_dict()
        payload['project_format_version']=38
        version=38
    if version == 38:
        payload=deepcopy(payload)
        from piriview.vascular.models import VascularAnnotations
        payload['vascular_annotations']=VascularAnnotations.from_dict(payload['vascular_annotations']).to_dict()
        payload['project_format_version']=39
        version=39
    if version == 39:
        payload=deepcopy(payload)
        # Shared optional ownership/visibility and arbitrary physical sampling plane.
        from piriview.project.measurements import decode_measurements, encode_measurements
        from piriview.vascular.models import VascularAnnotations
        payload['measurements']=encode_measurements(decode_measurements(payload['measurements']))
        payload['vascular_annotations']=VascularAnnotations.from_dict(payload['vascular_annotations']).to_dict()
        payload['project_format_version']=40
        version=40
    if version == 40:
        payload=deepcopy(payload)
        if any(item.get('surface') is not None for item in payload['measurements']):
            raise ValueError('CPR surface measurements require project format 41')
        # Optional explicit surface charts; existing LPS plane records stay intact.
        from piriview.project.measurements import decode_measurements,encode_measurements
        from piriview.vascular.models import VascularAnnotations
        payload['measurements']=encode_measurements(decode_measurements(payload['measurements']))
        payload['vascular_annotations']=VascularAnnotations.from_dict(payload['vascular_annotations']).to_dict()
        payload['project_format_version']=41
        version=41
    if version == 41:
        payload=deepcopy(payload)
        from piriview.vascular.models import VascularAnnotations
        vascular=payload['vascular_annotations']
        if not isinstance(vascular,dict) or not isinstance(vascular.get('paths'),(list,tuple)) or any(not isinstance(p,dict) for p in vascular['paths']):
            raise ValueError('Invalid vascular annotations in legacy project')
        if any(item.get('smooth_support') is not None for item in vascular['paths']):
            raise ValueError('Smooth-path support requires project format 42')
        payload['vascular_annotations']=VascularAnnotations.from_dict(vascular).to_dict()
        payload['project_format_version']=42
        version=42
    if version == 42:
        payload=deepcopy(payload)
        for cell in payload.get('navigation',{}).get('cells',[]):
            if cell.get('display_rotations'):
                raise ValueError('Display rotation requires project format 43')
        payload['project_format_version']=43
        version=43
    if version == 43:
        payload=deepcopy(payload)
        masks=payload.get('masks',[])
        if not isinstance(masks,list):raise ValueError('Invalid legacy segmentation records')
        for mask in masks:
            if not isinstance(mask,dict) or not isinstance(mask.get('labels',[]),list):raise ValueError('Invalid legacy segmentation labels')
            for label in mask.get('labels',[]):
                if not isinstance(label,dict) or not isinstance(label.get('key_contours',[]),list):raise ValueError('Invalid legacy contour keys')
                for key in label.get('key_contours',[]):
                    if not isinstance(key,dict):raise ValueError('Invalid legacy contour key')
                    if key.get('plane') is not None:raise ValueError('Physical contour keys require project format 44')
                    key['plane']=None
        payload['project_format_version']=44
        version=44
    if version == 44:
        payload=deepcopy(payload)
        from uuid import uuid5, NAMESPACE_URL
        for mask_index, mask in enumerate(payload.get('masks', [])):
            for label in mask.get('labels', []):
                label['label_id']=label.get('label_id') or uuid5(NAMESPACE_URL, f"{mask.get('segmentation_id', mask_index)}/{label.get('value', 0)}").hex
        from piriview.vascular.models import VascularAnnotations
        vascular=payload.get('vascular_annotations', {'paths':[], 'views':[]})
        if any(p.get('segmentation_origin') is not None for p in vascular['paths']) or any(v.get('show_diameter',False) for v in vascular['views']):
            raise ValueError('Segmentation provenance/diameter visibility requires project format 45')
        if 'vascular_annotations' in payload:payload['vascular_annotations']=VascularAnnotations.from_dict(vascular).to_dict()
        payload['project_format_version']=45
        version=45
    if version == 45:
        payload = deepcopy(payload)
        payload["workspace_state"] = None
        payload["project_format_version"] = 46
        version = 46
    if version != CURRENT_PROJECT_FORMAT_VERSION:
        raise ValueError(f"Unsupported project format version: {version}")
    return deepcopy(payload)


LEGACY_SCENE_KEYS = {'segmentation_id', 'visible_labels', 'cut_mode', 'cut_dataset_id',
                     'cut_orientation', 'cut_index', 'cut_visible'}

VERSION_12_SCENE_KEYS = LEGACY_SCENE_KEYS | {
    'clip_enabled', 'keep_positive', 'cap_mode', 'window_center', 'window_width',
    'surface_opacity', 'label_opacities',
}

VERSION_15_SCENE_KEYS = VERSION_12_SCENE_KEYS | {
    'volume_visible', 'volume_preset', 'volume_opacity', 'volume_quality',
}

VERSION_16_SCENE_KEYS = VERSION_15_SCENE_KEYS | {
    'volume_mode', 'projection_center', 'projection_width', 'crop_enabled',
    'crop_box_visible', 'crop_bounds',
}

VERSION_17_SCENE_KEYS = VERSION_16_SCENE_KEYS | {'cut_oblique', 'cut_tilt', 'cut_offset'}

VERSION_18_SCENE_KEYS = VERSION_17_SCENE_KEYS | {
    'fusion_id', 'pet_visible', 'pet_minimum', 'pet_maximum', 'pet_colormap',
    'pet_opacity', 'pet_mode', 'pet_plane', 'cut_handles',
}

VERSION_19_SCENE_KEYS = VERSION_18_SCENE_KEYS | {
    'surface_smoothing', 'surface_decimation', 'heatmap_source_id',
    'heatmap_minimum', 'heatmap_maximum', 'heatmap_colormap', 'heatmap_legend',
}

VERSION_20_SCENE_KEYS = VERSION_19_SCENE_KEYS | {
    'heatmap_mode', 'heatmap_opacity', 'heatmap_curve',
}
