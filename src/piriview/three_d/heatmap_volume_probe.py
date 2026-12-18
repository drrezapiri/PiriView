"""Rendered masked-volume oracles, separate from no-context CI unit tests."""
from dataclasses import replace
import time
import numpy as np


def check_heatmap_volume(output):
    import vtk
    from PIL import Image
    from piriview.three_d.backend_vtk import PatientScene, VtkScene, volume_property
    from piriview.three_d.fusion_probe import fusion_phantom
    from piriview.three_d.models import SceneImage

    data = fusion_phantom()
    # Constant scalar source: only the selected mask determines rendered support.
    source = SceneImage('scalar', 'Scalar field', np.full(data.mask_values.shape, 1000., np.float32),
                        data.mask_affine, 500., 1000., 'intensity')
    state = replace(data.state, visible_labels=(7,), heatmap_source_id='image:scalar',
        heatmap_mode='volume', heatmap_minimum=0., heatmap_maximum=1000.,
        heatmap_colormap='Grayscale', heatmap_legend=False, heatmap_opacity=1.,
        heatmap_curve='uniform', volume_visible=False, pet_visible=False)
    data = replace(data, state=state, available_images=(
        SceneImage('ct', 'CT', data.image_values, data.image_affine), source))
    window = vtk.vtkRenderWindow(); window.SetOffScreenRendering(1); window.SetSize(300, 300)
    scene = PatientScene(window, data)
    reference_window = vtk.vtkRenderWindow(); reference_window.SetOffScreenRendering(1); reference_window.SetSize(300, 300)
    reference = VtkScene(reference_window)
    prop = volume_property((1., 1., 1.), 0., 1., 1.); prop.SetInterpolationTypeToNearest()
    direct = reference.add_single_volume((data.mask_values == 7).astype(np.float32), data.mask_affine, prop)
    checks = {}; timings = []
    def pixels(s, name=None, preview=False):
        scene.set_state(s, interactive=preview); image = scene.capture()
        if name: Image.fromarray(image).save(output/(name+'.png'))
        return image
    def overlap(a, b):
        a, b = a.max(2)>45, b.max(2)>45
        return bool((a|b).sum()>300 and (a&b).sum()/max(1, (a|b).sum()) > .9)
    try:
        for name, direction in [('superior',(0,0,1)), ('anterior',(0,-1,.2)), ('posterior',(0,1,.2))]:
            scene.fit(direction)
            reference.renderer.GetActiveCamera().DeepCopy(scene.renderer.GetActiveCamera())
            checks['heatmap_volume_full_affine_'+name] = overlap(scene.capture(), reference.capture())
        scene.fit((0,0,1)); reference.renderer.GetActiveCamera().DeepCopy(scene.renderer.GetActiveCamera())
        uncut = pixels(state, 'heatmap_volume_affine')
        for side in (True, False):
            cut = replace(state, clip_enabled=True, cut_oblique=True, cut_tilt=(27.,-19.), keep_positive=side)
            image = pixels(cut)
            direct.GetMapper().RemoveAllClippingPlanes(); direct.GetMapper().AddClippingPlane(scene.clip_plane)
            checks[f'heatmap_volume_oblique_side_{side}'] = overlap(image, reference.capture())
        direct.GetMapper().RemoveAllClippingPlanes()
        from piriview.three_d.cropping import native_crop_bounds
        crop = replace(state, crop_enabled=True, crop_bounds=(0., .45, 0., 1., 0., 1.))
        direct.GetMapper().CroppingOn(); direct.GetMapper().SetCroppingRegionFlagsToSubVolume()
        direct.GetMapper().SetCroppingRegionPlanes(native_crop_bounds(data.mask_values.shape, crop.crop_bounds))
        cropped = pixels(crop, 'heatmap_volume_crop')
        checks['heatmap_volume_ct_crop'] = overlap(cropped, reference.capture())
        checks['heatmap_volume_crop_removes_samples'] = bool((cropped.max(2)>45).sum() < (uncut.max(2)>45).sum()*.7)
        # Simultaneous CT/PET + heatmap retains each existing source's affine.
        ct = replace(state, heatmap_opacity=0., volume_visible=True)
        checks['heatmap_compositor_ct_affine'] = overlap(pixels(ct), pixels(replace(ct, heatmap_source_id=None, visible_labels=())))
        pet = replace(state, heatmap_opacity=0., pet_visible=True, pet_opacity=.6)
        checks['heatmap_compositor_pet_affine'] = overlap(pixels(pet), pixels(replace(pet, heatmap_source_id=None, visible_labels=())))
        checks['heatmap_crop_does_not_crop_pet'] = bool(np.abs(pixels(pet).astype(float)-pixels(
            replace(pet, crop_enabled=True, crop_bounds=crop.crop_bounds))).mean() < .1)
        all_layers = replace(state, volume_visible=True, volume_opacity=.2, pet_visible=True,
                             pet_opacity=.4, heatmap_opacity=.15, cut_oblique=True, clip_enabled=True)
        pixels(all_layers, 'heatmap_ct_pet_combined')
        grid = scene._heatmap_grid; actor = scene.heatmap_volumes.actor
        for i in range(16):
            start = time.perf_counter()
            scene.set_state(replace(all_layers, cut_tilt=(i*2., -i), cut_offset=i*.1), interactive=True)
            timings.append((time.perf_counter()-start)*1000)
        start = time.perf_counter(); scene.set_state(scene.state)
        settle = (time.perf_counter()-start)*1000
        checks['heatmap_drag_reuses_grid_and_compositor'] = bool(scene._heatmap_grid is grid and scene.heatmap_volumes.actor is actor)
        (output/'heatmap_volume_timing.json').write_text(__import__('json').dumps({
            'workload': '25x31x37 mask/CT, 18x20x22 PET; four-input composite, 300x300 pixels; 16 preview frames',
            'preview_median_ms': float(np.median(timings)), 'preview_p95_ms': float(np.percentile(timings,95)),
            'settled_ms': settle, 'target_gpu_guarantee': False}, indent=2))
    finally:
        scene.close(); reference.close()
    # An interior hotspot is absent on the surface, but visible through the
    # scalar volume. Both values and position are independently known.
    scalar = np.zeros(data.mask_values.shape, np.float32); scalar[10:15,12:18,15:21] = 1000.
    source = replace(source, values=scalar)
    state = replace(state, heatmap_curve='linear', heatmap_opacity=.4, fusion_id=None)
    data = replace(data, state=state, available_images=(data.available_images[0], source))
    window = vtk.vtkRenderWindow(); window.SetOffScreenRendering(1); window.SetSize(300,300)
    scene = PatientScene(window, data)
    try:
        scene.fit((0,0,1)); image = scene.capture(); Image.fromarray(image).save(output/'heatmap_volume_interior.png')
        from piriview.three_d.geometry import transform_points
        point = transform_points([[17.5,14.5,12.]], data.mask_affine)[0]
        scene.renderer.SetWorldPoint(*point,1.); scene.renderer.WorldToDisplay()
        expected = scene.renderer.GetDisplayPoint()
        yy,xx = np.nonzero(image.max(2)>100)
        checks['heatmap_interior_hotspot_position'] = bool(len(xx)>100 and np.hypot(xx.mean()-expected[0],yy.mean()-(299-expected[1]))<3.)
        checks['heatmap_no_background_leak'] = bool(np.count_nonzero(image[:25].max(2)>40)==0)
        scene.set_state(replace(state, heatmap_mode='surface'))
        checks['heatmap_interior_not_surface_color'] = bool(np.count_nonzero(scene.capture().max(2)>100)<20)
        scene.set_state(replace(state, visible_labels=()))
        checks['heatmap_empty_selection_transparent'] = bool(np.count_nonzero(scene.capture().max(2)>40)==0)
    finally:
        scene.close()
    checks.update(check_heatmap_depth(output))
    return checks


def check_heatmap_depth(output):
    """Three independently placed slabs: CT, heatmap, PET in that depth order."""
    import vtk
    from PIL import Image
    from piriview.three_d.backend_vtk import PatientScene
    from piriview.three_d.models import SceneData, SceneFusion, SceneImage, SceneLabel, SceneState
    shape = (33, 25, 25); mask = np.zeros(shape, np.uint8); mask[13:19,5:20,5:20] = 7
    ct = np.full(shape,-1000.,np.float32); ct[3:9,5:20,5:20] = 1000.
    pet = np.zeros(shape,np.float32); pet[23:29,5:20,5:20] = 3.
    scalar = np.full(shape,500.,np.float32)
    affine = np.eye(4); affine[:3,3] = (-12.,-12.,-16.)
    sources = (SceneImage('ct','CT',ct,affine), SceneImage('scalar','Heatmap',scalar,affine))
    fusion = SceneFusion('fusion:depth','Depth','ct',SceneImage('pet','PET',pet,affine),'counts',0.,8.,'Hot')
    state = SceneState('mask',(7,),'image','ct',cut_visible=False,clip_enabled=False,
        volume_visible=True,volume_preset='bone',volume_opacity=1.,fusion_id=fusion.fusion_id,
        pet_visible=True,pet_opacity=1.,heatmap_source_id='image:scalar',heatmap_mode='volume',
        heatmap_colormap='Rainbow',heatmap_minimum=0.,heatmap_maximum=1000.,heatmap_legend=False,
        heatmap_curve='uniform',heatmap_opacity=1.)
    data = SceneData(state,'Depth',mask,affine,(SceneLabel(7,'Middle',(255,255,255)),),
        ct,affine,'ct','CT',available_images=sources,available_fusions=(fusion,))
    window = vtk.vtkRenderWindow(); window.SetOffScreenRendering(1); window.SetSize(220,220)
    scene = PatientScene(window,data)
    def center(s,direction,name):
        scene.set_state(s); scene.fit(direction); pixels = scene.capture()
        Image.fromarray(pixels).save(output/(name+'.png'))
        return pixels[105:115,105:115].mean((0,1))
    try:
        near_pet = center(state,(0,0,1),'heatmap_depth_pet_front')
        near_ct = center(state,(0,0,-1),'heatmap_depth_ct_front')
        middle_a = center(replace(state,pet_visible=False),(0,0,1),'heatmap_depth_middle_front')
        middle_b = center(replace(state,volume_visible=False),(0,0,-1),'heatmap_depth_middle_back')
        return {
            'heatmap_depth_pet_front': bool(near_pet[0] > near_pet[1]*2),
            'heatmap_depth_ct_front': bool(near_ct[1] > near_ct[0]*.7 and near_ct[2] > 50),
            'heatmap_depth_middle_both_sides': bool(all(c[1] > c[0]*1.4 and c[1] > c[2]*1.4 for c in (middle_a,middle_b))),
        }
    finally:
        scene.close()
