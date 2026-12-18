"""Rendered regression for oblique CT/surface alignment and retained half-spaces."""
from dataclasses import replace
import numpy as np


def check_oblique(output):
    import vtk
    from PIL import Image
    from piriview.three_d.backend_vtk import PatientScene
    from piriview.three_d.models import SceneData, SceneLabel, SceneState
    from piriview.three_d.oblique import oblique_plane
    shape = (25, 31, 37)
    mask = np.zeros(shape, dtype=np.uint8); mask[4:21, 5:25, 6:30] = 7
    image = np.where(mask, 1000., -1000.).astype(np.float32)
    affine = np.array([[0., -.8, .15, 120.], [-.7, 0., .1, 80.],
                       [0., 0., 2.5, -140.], [0., 0., 0., 1.]])
    state = SceneState('oblique', (), 'image', 'ct', 'axial', 12, False,
        cut_oblique=True, cut_tilt=(27., -19.), cut_offset=1.5,
        volume_visible=True, volume_preset='bone', volume_opacity=1., volume_quality='high')
    data = SceneData(state, 'Oblique phantom', mask, affine,
        (SceneLabel(7, 'Block', (255, 255, 255)),), image, affine, 'ct', 'Synthetic CT')
    window = vtk.vtkRenderWindow(); window.SetOffScreenRendering(1); window.SetSize(360, 360)
    scene = PatientScene(window, data); checks = {}
    try:
        scene.fit((0, -1, .65))
        for keep in (True, False):
            scene.set_state(replace(state, keep_positive=keep))
            volume = scene.capture()
            scene.set_state(replace(state, keep_positive=keep, visible_labels=(7,), volume_visible=False))
            surface = scene.capture()
            Image.fromarray(volume).save(output/f'oblique_ct_{keep}.png')
            Image.fromarray(surface).save(output/f'oblique_surface_{keep}.png')
            vf, sf = volume.mean(axis=2)>25, surface.mean(axis=2)>25
            union = np.count_nonzero(vf | sf)
            overlap = np.count_nonzero(vf & sf) / max(1, union)
            checks[f'oblique_affine_alignment_side_{keep}'] = bool(union > 1000 and overlap > .85)
        plane = oblique_plane(shape, affine, state)
        scene.set_state(replace(state, visible_labels=(7,), volume_visible=False, cut_visible=True))
        scene.fit(tuple(-np.asarray(plane.normal)))
        scene.renderer.SetWorldPoint(*plane.origin, 1.); scene.renderer.WorldToDisplay()
        x, y, _ = scene.renderer.GetDisplayPoint(); x, y = round(x), 359-round(y)
        bright = scene.capture(); Image.fromarray(bright).save(output/'oblique_cap.png')
        scene.set_state(replace(scene.state, window_center=2000., window_width=100.))
        dark = scene.capture()
        checks['oblique_opaque_ct_cap_window'] = bool(
            bright[y-2:y+3, x-2:x+3].mean() > 240 and dark[y-2:y+3, x-2:x+3].mean() < 10)
        scene.set_state(replace(scene.state, cut_offset=10000., cap_mode='full'))
        checks['oblique_outside_source_has_no_false_face'] = bool(scene.plane.GetMapper().GetInput().GetNumberOfCells() == 0)
    finally:
        scene.close()
    return checks
