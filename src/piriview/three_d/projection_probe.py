"""Rendered scalar-extrema/crop oracle, run only after the graphics gate."""
from dataclasses import replace
import numpy as np


def check_projection_crop(output):
    import vtk
    from PIL import Image
    from piriview.three_d.backend_vtk import PatientScene
    from piriview.three_d.geometry import transform_points
    from piriview.three_d.models import SceneData, SceneState
    checks = {}
    # Two uniform slabs give independent analytical ray extrema. The full
    # reflected, rotated anisotropic affine is deliberately not a bounds proxy.
    shape = (32, 32, 32)
    image = np.full(shape, -200., dtype=np.float32); image[16:] = 200.
    affine = np.array([[0, -1.3, 0, 71], [-.7, 0, 0, -98], [0, 0, 2.5, 24], [0, 0, 0, 1.]])
    state = SceneState('projection', (), 'image', 'ct', 'sagittal', 16, False,
        clip_enabled=False, volume_visible=True, volume_opacity=1., volume_quality='high',
        volume_mode='mip', projection_center=0., projection_width=800.)
    data = SceneData(state, 'Projection crop oracle', np.zeros(shape, np.uint8), affine, (), image, affine, 'ct')
    window = vtk.vtkRenderWindow(); window.SetOffScreenRendering(1); window.SetSize(240, 240)
    scene = PatientScene(window, data)
    def sample(pixels, native):
        point = transform_points([native], affine)[0]
        scene.renderer.SetWorldPoint(*point, 1.); scene.renderer.WorldToDisplay()
        x, y, _ = scene.renderer.GetDisplayPoint(); x = round(x); y = pixels.shape[0] - 1 - round(y)
        return float(pixels[y-1:y+2, x-1:x+2].mean())
    try:
        scene.renderer.GetActiveCamera().ParallelProjectionOn(); scene.fit((0, 0, 1))
        for mode, expected in (('mip', 191.25), ('minip', 63.75)):
            scene.set_state(replace(state, volume_mode=mode))
            pixels = scene.capture(); Image.fromarray(pixels).save(output / f'ct_{mode}_oracle.png')
            checks[f'{mode}_original_scalar_extremum'] = abs(sample(pixels, (16, 16, 16)) - expected) < 12
        cropped = replace(state, volume_mode='minip', crop_enabled=True,
                          crop_bounds=(.2, .8, .2, .8, .6, .9))
        scene.set_state(cropped); pixels = scene.capture()
        Image.fromarray(pixels).save(output / 'ct_minip_crop_oracle.png')
        checks['crop_changes_minip_ray_extent'] = abs(sample(pixels, (16, 16, 24)) - 191.25) < 12
        checks['crop_affine_removes_exterior'] = sample(pixels, (3, 16, 24)) < 25
        scene.set_state(replace(cropped, volume_mode='mip'))
        checks['mip_crop_empty_ray_is_transparent'] = sample(scene.capture(), (3, 16, 24)) < 25
        scene.set_state(replace(cropped, clip_enabled=True)); pixels = scene.capture()
        checks['crop_plus_native_cutaway'] = (sample(pixels, (10, 16, 24)) < 25
            and abs(sample(pixels, (22, 16, 24)) - 191.25) < 12)
        scene.set_state(state)
        checks['crop_reset_restores_extent'] = abs(sample(scene.capture(), (3, 16, 24)) - 191.25) < 12
    finally:
        scene.close()
    return checks
