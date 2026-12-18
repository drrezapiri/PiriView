"""Synthetic rendered-pixel gate for clipping and opaque, holed CT caps.

Called only by the isolated diagnostic, after graphics availability is checked.
"""
from dataclasses import replace
import numpy as np


def check_cutaway(output):
    import vtk
    from PIL import Image
    from piriview.three_d.backend_vtk import PatientScene
    from piriview.three_d.models import SceneData, SceneLabel, SceneState
    checks = {}
    mask = np.zeros((17, 17, 17), dtype=np.uint8)
    mask[1:16, 2:15, 2:15] = 7
    mask[:, 7:10, 7:10] = 0
    image = np.full(mask.shape, 250., dtype=np.float32)
    affine = np.eye(4); affine[:3, 3] = -8
    data = SceneData(SceneState('synthetic', (7,), 'image', 'ct', 'axial', 8),
        'Cutaway phantom', mask, affine, (SceneLabel(7, 'Shell', (0, 255, 0)),),
        image, affine, 'ct', 'Synthetic CT')
    window = vtk.vtkRenderWindow(); window.SetOffScreenRendering(1); window.SetSize(240, 240)
    scene = PatientScene(window, data)
    def pixel_at(pixels, point):
        scene.renderer.SetWorldPoint(*point, 1.); scene.renderer.WorldToDisplay()
        x, y, _ = scene.renderer.GetDisplayPoint()
        x, y = int(round(x)), pixels.shape[0] - 1 - int(round(y))
        return pixels[y-1:y+2, x-1:x+2].mean(axis=(0, 1))
    try:
        scene.fit((0, 0, -1))
        pixels = scene.capture(); Image.fromarray(pixels).save(output / 'cutaway_cap.png')
        cap = pixel_at(pixels, (-4, 0, 0)); hole = pixel_at(pixels, (0, 0, 0))
        checks['cutaway_original_ct_cap'] = bool(np.min(cap) > 240)
        checks['cutaway_hole_has_no_black_plane'] = bool(np.max(hole) < 25)
        scene.set_state(replace(data.state, keep_positive=False))
        pixels = scene.capture(); Image.fromarray(pixels).save(output / 'cutaway_flipped.png')
        front = pixel_at(pixels, (-4, 0, -6))
        checks['cutaway_flip_retains_opposite_surface'] = bool(front[1] > front[0] + 60)
        scene.set_state(replace(data.state, clip_enabled=False))
        front = pixel_at(scene.capture(), (-4, 0, -6))
        checks['cutaway_disable_restores_whole_surface'] = bool(front[1] > front[0] + 60)
        scene.set_state(replace(data.state, window_center=500, window_width=100))
        dark = pixel_at(scene.capture(), (-4, 0, 0))
        checks['cutaway_window_level_updates_pixels'] = bool(np.max(dark) < 10)
        # With the plane hidden, side view proves clipped pixels disappear even
        # when there is no opaque plane to hide the unwanted half.
        scene.set_state(replace(data.state, cut_visible=False))
        scene.fit((0, -1, 0))
        pixels = scene.capture(); Image.fromarray(pixels).save(output / 'cutaway_side.png')
        removed, retained = pixel_at(pixels, (-4, -5, -4)), pixel_at(pixels, (-4, -5, 4))
        checks['cutaway_half_space_removed_without_plane'] = bool(np.max(removed) < 25 and retained[1] > retained[0] + 60)
        scene.set_state(replace(scene.state, surface_opacity=0))
        invisible = pixel_at(scene.capture(), (-4, -5, 4))
        checks['cutaway_zero_opacity_hides_surface'] = bool(np.max(invisible) < 25)
    finally:
        scene.close()

    # Render the dev45 CT layer itself. A side view makes the axial half-space
    # measurable without relying on an opaque cut face or segment surface.
    size = 33
    mask = np.zeros((size, size, size), dtype=np.uint8)
    mask[3:-3, 3:-3, 3:-3] = 7
    image = np.full(mask.shape, -1000., dtype=np.float32)
    image[3:-3, 3:-3, 3:-3] = 1000.
    affine = np.eye(4); affine[:3, 3] = -16
    state = SceneState('volume', (), 'image', 'ct', 'axial', 16, False,
        clip_enabled=False, volume_visible=True, volume_preset='bone',
        volume_opacity=.8, volume_quality='high')
    data = SceneData(state, 'CT volume phantom', mask, affine,
        (SceneLabel(7, 'Block', (0, 255, 0)),), image, affine, 'ct', 'Synthetic CT')
    window = vtk.vtkRenderWindow(); window.SetOffScreenRendering(1); window.SetSize(240, 240)
    scene = PatientScene(window, data)
    try:
        scene.fit((0, -1, 0))
        full = scene.capture(); Image.fromarray(full).save(output / 'ct_volume_full.png')
        scene.set_state(replace(state, clip_enabled=True))
        clipped = scene.capture(); Image.fromarray(clipped).save(output / 'ct_volume_clipped.png')
        scene.set_state(replace(scene.state, keep_positive=False))
        flipped = scene.capture(); Image.fromarray(flipped).save(output / 'ct_volume_flipped.png')
        scene.set_state(replace(scene.state, volume_opacity=.2))
        faint = scene.capture()
        def occupied(pixels):
            return int(np.count_nonzero(pixels.mean(axis=2) > 50))
        full_count, clipped_count, flipped_count = map(occupied, (full, clipped, flipped))
        checks['ct_volume_renders'] = bool(full.std() > 20 and full_count > 1000)
        checks['ct_volume_shared_cutaway'] = bool(.35 * full_count < clipped_count < .65 * full_count)
        checks['ct_volume_flip_retains_opposite_half'] = bool(
            .85 * clipped_count < flipped_count < 1.15 * clipped_count)
        checks['ct_volume_opacity_changes_render'] = bool(faint.mean() < flipped.mean() * .85)
    finally:
        scene.close()

    # A direct patient CT volume must retain the complete image affine.  The
    # former vtkMultiVolume proxy reported correct world bounds but rendered a
    # reflected/rotated, anisotropic NIfTI grid far from the matching surface.
    shape = (25, 31, 37)
    mask = np.zeros(shape, dtype=np.uint8)
    mask[4:21, 5:25, 6:30] = 7
    image = np.full(shape, -1000., dtype=np.float32)
    image[mask == 7] = 1000.
    affine = np.array([[0., -.8, 0., 120.], [-.7, 0., 0., 80.],
                       [0., 0., 2.5, -140.], [0., 0., 0., 1.]])
    state = SceneState('aligned-volume', (), 'image', 'ct', 'axial', 12, False,
        clip_enabled=False, volume_visible=True, volume_preset='bone',
        volume_opacity=1., volume_quality='high')
    data = SceneData(state, 'Affine alignment phantom', mask, affine,
        (SceneLabel(7, 'Block', (255, 255, 255)),), image, affine, 'ct', 'Synthetic CT')
    window = vtk.vtkRenderWindow(); window.SetOffScreenRendering(1); window.SetSize(400, 400)
    scene = PatientScene(window, data)
    try:
        scene.fit((0, -1, .65))
        volume_pixels = scene.capture()
        scene.set_state(replace(state, visible_labels=(7,), volume_visible=False))
        surface_pixels = scene.capture()
        volume_foreground = volume_pixels.mean(axis=2) > 25
        surface_foreground = surface_pixels.mean(axis=2) > 25
        union = np.count_nonzero(volume_foreground | surface_foreground)
        intersection = np.count_nonzero(volume_foreground & surface_foreground)
        volume_points = np.argwhere(volume_foreground)
        surface_points = np.argwhere(surface_foreground)
        centroid_error = (float(np.linalg.norm(volume_points.mean(axis=0) - surface_points.mean(axis=0)))
                          if len(volume_points) and len(surface_points) else float('inf'))
        overlap = intersection / union if union else 0.
        checks['ct_volume_nonidentity_affine_alignment'] = bool(overlap > .85 and centroid_error < 3.)
        Image.fromarray(volume_pixels).save(output / 'ct_volume_affine.png')
        Image.fromarray(surface_pixels).save(output / 'ct_surface_affine.png')
    finally:
        scene.close()
    return checks
