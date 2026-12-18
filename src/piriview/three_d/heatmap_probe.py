"""Rendered regression for quantitative surface colors and their legend."""
from dataclasses import replace

import numpy as np


def check_heatmap(output):
    import vtk
    from PIL import Image
    from vtk.util.numpy_support import vtk_to_numpy
    from piriview.three_d.backend_vtk import PatientScene
    from piriview.three_d.models import SceneData, SceneImage, SceneLabel, SceneState

    shape = (25, 25, 25)
    z, y, x = np.indices(shape)
    mask = np.zeros(shape, dtype=np.uint8)
    mask[3:22, 3:22, 3:22] = 7
    values = x.astype(np.float32) * 10
    affine = np.eye(4); affine[:3, 3] = -12
    state = SceneState('heatmap', (7,), cut_visible=False, clip_enabled=False,
        heatmap_source_id='image:ct', heatmap_minimum=0., heatmap_maximum=240.,
        heatmap_colormap='Rainbow', heatmap_legend=True)
    source = SceneImage('ct', 'Synthetic quantitative source', values, affine, 120., 240., 'HU')
    data = SceneData(state, 'Heatmap phantom', mask, affine,
        (SceneLabel(7, 'Block', (20, 220, 40)),), available_images=(source,))
    window = vtk.vtkRenderWindow(); window.SetOffScreenRendering(1); window.SetSize(360, 300)
    scene = PatientScene(window, data); checks = {}
    try:
        scene.fit((0., -1., .25))
        pixels = scene.capture(); Image.fromarray(pixels).save(output/'heatmap_surface.png')
        scalars = vtk_to_numpy(scene.surfaces[7].GetMapper().GetInput().GetPointData().GetScalars())
        checks['heatmap_samples_original_values'] = bool(
            np.nanmin(scalars) >= 20. - 1e-4 and np.nanmax(scalars) <= 220. + 1e-4
            and np.nanmax(scalars) - np.nanmin(scalars) > 150.)
        checks['heatmap_legend_visible_with_units'] = bool(
            scene.heatmap_legend.GetVisibility() and scene.heatmap_legend.GetTitle() == 'HU')
        solid = scene.surfaces[7]
        scene.set_state(replace(state, heatmap_colormap='Grayscale', heatmap_legend=False))
        checks['heatmap_display_change_reuses_surface'] = bool(
            scene.surfaces[7] is solid and not scene.heatmap_legend.GetVisibility())
        scene.set_state(replace(state, heatmap_source_id=None))
        solid_pixels = scene.capture(); Image.fromarray(solid_pixels).save(output/'heatmap_solid.png')
        checks['heatmap_disable_restores_solid_surface'] = bool(
            scene.surfaces[7] is not solid and not scene.surfaces[7].GetMapper().GetScalarVisibility())
        checks['heatmap_colormap_changes_surface_pixels'] = bool(
            np.abs(pixels.astype(np.int16) - solid_pixels.astype(np.int16)).mean() > 2.)
    finally:
        scene.close()
    return checks
