"""Image-space oracle for missing coverage on independent volume paths."""
from dataclasses import replace

import numpy as np


def check_masked_scalars(output):
    import vtk
    from PIL import Image
    from piriview.three_d.backend_vtk import PatientScene
    from piriview.three_d.models import SceneData, SceneFusion, SceneImage, SceneLabel, SceneState

    shape = (24, 24, 32)
    ct = np.full(shape, np.nan, np.float32)
    for x, value in ((4, -100.), (12, 0.), (20, 100.)):
        ct[4:20, 4:20, x:x+5] = value
    overlay = ct.copy()
    mask = np.isfinite(ct).astype(np.uint8)
    affine = np.diag([1.25, 1., 1.5, 1.])
    affine[:3, 3] = [-13., -10., 20.]
    source = SceneImage('ct', 'Masked CT', ct, affine, 0., 400., 'HU')
    fusion = SceneFusion('fusion:lung', 'Lung pair', 'ct',
        SceneImage('iodine', 'Masked perfusion', overlay, affine), 'source values', -200., 200., 'Grayscale')
    state = SceneState('mask', (), 'image', 'ct', cut_visible=False, clip_enabled=False,
        volume_visible=True, volume_opacity=1., volume_quality='high', volume_mode='mip',
        projection_center=0., projection_width=400.)
    data = SceneData(state, 'Lung phantom', mask, affine, (SceneLabel(1, 'Perfusion defect', (220, 60, 10)),),
        ct, affine, 'ct', source.name, 0., 400., (source,), (fusion,))
    window = vtk.vtkRenderWindow()
    window.SetOffScreenRendering(1)
    window.SetSize(280, 240)
    scene = PatientScene(window, data)
    checks = {}
    try:
        scene.fit((0, 0, 1))

        def samples(settings, name):
            scene.set_state(settings)
            pixels = scene.capture()
            Image.fromarray(pixels).save(output / f'masked_{name}.png')
            result = []
            for x in (6, 14, 22, 28, 19):
                scene.renderer.SetWorldPoint(*(affine @ (x, 12, 12, 1.)))
                scene.renderer.WorldToDisplay()
                px, py, _ = scene.renderer.GetDisplayPoint()
                row, col = pixels.shape[0] - 1 - round(py), round(px)
                result.append(pixels[row-1:row+2, col-1:col+2].mean())
            return np.array(result)

        for mode in ('mip', 'minip'):
            levels = samples(replace(state, volume_mode=mode), mode)
            checks[f'masked_{mode}_signed_extrema_and_zero'] = bool(np.allclose(levels[:3], (64, 128, 191), atol=8))
            checks[f'masked_{mode}_excluded_background'] = bool(levels[3] < 22)
        ct_state = replace(state, volume_mode='composite', volume_preset='lung')
        overlay_state = replace(ct_state, fusion_id=fusion.fusion_id, volume_visible=False,
                                pet_visible=True, pet_minimum=-200., pet_maximum=200., pet_opacity=1.)
        for name, settings in [('ct', ct_state), ('perfusion', overlay_state),
                               ('fusion', replace(overlay_state, volume_visible=True)),
                               ('combined', replace(overlay_state, volume_visible=True, visible_labels=(1,),
                                    heatmap_source_id='pet:fusion:lung', heatmap_mode='volume',
                                    heatmap_minimum=-200., heatmap_maximum=200., heatmap_legend=False))]:
            levels = samples(settings, name)
            checks[f'masked_{name}_zero_visible_and_exterior_clear'] = bool(levels[1] > 28 and levels[3] < 22)
            checks[f'masked_{name}_no_interpolation_across_gap'] = bool(abs(levels[4] - levels[3]) < 2)
        cropped = samples(replace(state, crop_enabled=True, crop_bounds=(.35, .6, 0., 1., 0., 1.)), 'crop')
        checks['masked_crop_keeps_only_zero_band'] = bool(
            abs(cropped[1] - 128) < 8 and max(cropped[0], cropped[2]) < 22)
        clipped = samples(replace(state, cut_orientation='sagittal', cut_index=18,
                                  clip_enabled=True, keep_positive=True), 'clip')
        checks['masked_clip_keeps_positive_band'] = bool(
            abs(clipped[2] - 191) < 8 and max(clipped[0], clipped[1]) < 22)
    finally:
        scene.close()
    return checks
