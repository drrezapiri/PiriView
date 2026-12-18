"""Capture actual PiriView PatientScene views, controls, PNGs and MP4s on a qualifying EGL host."""
from dataclasses import replace
from pathlib import Path
import sys

import numpy as np
from PIL import Image
import vtk
from PySide6.QtWidgets import QApplication
import capture
from piriview.three_d.backend_vtk import PatientScene
from piriview.three_d.package import read_scene
from piriview.three_d.presentation import AnatomicalOrientationMarker, save_screenshot, screenshot_metadata
from piriview.three_d.video import export_rotation_video
from piriview.ui.three_d_scene import ThreeDSceneControls

FRONT = (0., -1., 0.)
TOP = (0., 0., 1.)
SIDE = (1., 0., 0.)
SLOPE = (0., -1., .65)
INSIDE = (2, 3, 4, 5)


class Study:
    def __init__(self, source):
        data = read_scene(root/source)
        self.data = data
        self.original = data.mask_values.copy()
        self.base = replace(data.state, clip_enabled=False, cut_visible=False)
        window = vtk.vtkRenderWindow()
        window.SetOffScreenRendering(True)
        window.SetSize(840, 620)
        self.scene = PatientScene(window, data)
        self.interactor = vtk.vtkGenericRenderWindowInteractor()
        self.interactor.SetRenderWindow(window)
        self.interactor.Initialize()
        self.marker = AnatomicalOrientationMarker(self.interactor)
        self.panel = ThreeDSceneControls(data)
        self.panel.resize(510, 750)
        self.panel.show()

    def take(self, name, state, direction=SLOPE, zoom=1., *, tab=None, fit=True, movie=0):
        scene = self.scene
        scene.set_state(state)
        if fit:
            scene.fit(direction)
            scene.renderer.GetActiveCamera().Zoom(zoom)
        pixels = scene.capture()
        metadata = screenshot_metadata(self.data, state, vtk_version=vtk.vtkVersion.GetVTKVersion(),
                                       size=(pixels.shape[1], pixels.shape[0]))
        path = capture.output/(name+'.png')
        save_screenshot(path, pixels, metadata)
        assert 'PiriView3D' in Image.open(path).info
        print(name, pixels.std(), [a.GetMapper().GetInput().GetNumberOfPolys()
              for a in scene.surfaces.values() if a is not None and a.GetVisibility()])
        if tab:
            self.panel.bind_scene(state)
            if movie == 6:
                self.panel.video_resolution.setCurrentIndex(1)
            self.panel.show_grid(scene._heatmap_grid)
            tabs = self.panel.tabs
            tabs.setCurrentIndex(next(i for i in range(tabs.count()) if tabs.tabText(i) == tab))
            capture.shot(self.panel, 'panel-'+name)
        if movie and '--films' in sys.argv:
            final = movie == 6
            filename = 'PiriView_3D_Demonstration' if final else 'exercise'+str(movie)
            camera = scene.renderer.GetActiveCamera()
            before = camera.GetPosition()
            export_rotation_video(scene, root/(filename+'.mp4'), duration=8 if final else 4,
                                  fps=30 if final else 15, direction=-1, center=camera.GetFocalPoint(),
                                  size=(1280, 720) if final else None)
            assert tuple(scene.window.GetSize()) == (840, 620)
            np.testing.assert_allclose(camera.GetPosition(), before)
        np.testing.assert_array_equal(self.data.mask_values, self.original)

    def close(self):
        self.panel.close()
        self.marker.close()
        self.interactor.SetRenderWindow(None)
        self.scene.close()


def objects():
    s = Study('shells')
    take = s.take
    take('first', s.data.state, tab='Cut plane')
    one = replace(s.base, visible_labels=(4,))
    take('fork', one, FRONT, 1.18, movie=1)
    take('forkside', one, SIDE, 1.18)
    take('forktop', one, TOP, 1.18)
    take('pearl', replace(one, visible_labels=(2,)))
    take('beads', replace(one, visible_labels=(5,)))
    all_labels = replace(s.base, visible_labels=(1, *INSIDE))
    take('opaque', all_labels, FRONT, 1.38)
    group = replace(one, visible_labels=INSIDE)
    take('inside', group, FRONT, fit=False, movie=2)
    soft = replace(all_labels, label_opacities=((1, .12),))
    take('nested', soft, FRONT, fit=False, tab='Segments', movie=3)
    take('shellcut', replace(all_labels, clip_enabled=True, cut_orientation='coronal', cut_index=48), FRONT, 1.32)
    cut = replace(all_labels, cut_mode='segmentation', cut_dataset_id=None, clip_enabled=True, cut_visible=True)
    take('filled', cut, (0., -1., -1.), 1.24)
    take('sloped', replace(cut, cut_oblique=True, cut_tilt=(34., 15.), cut_offset=3.), (0., -1., -1.), 1.24,
         tab='Cut plane')
    take('branch', one, SLOPE, 1.22)
    smooth = replace(one, surface_smoothing='medium')
    take('silk', smooth, fit=False)
    take('reduce', replace(smooth, surface_decimation=.8), fit=False)
    h = replace(group, heatmap_source_id=s.data.heatmap_sources[0].source_id,
                heatmap_minimum=0., heatmap_maximum=120.)
    take('rainbow', h, FRONT, 1.12, tab='Heatmap', movie=4)
    take('narrow', replace(h, heatmap_minimum=40., heatmap_maximum=80.), fit=False)
    take('hot', replace(h, heatmap_colormap='Hot'), fit=False)
    vol = replace(h, heatmap_mode='volume', heatmap_resolution='original')
    take('rampvol', vol, fit=False)
    take('uniform', replace(vol, heatmap_curve='uniform'), fit=False)
    take('coarse', replace(vol, heatmap_resolution='low'), fit=False)
    custom = replace(vol, heatmap_curve='custom', heatmap_opacity_points=((0., 0.), (.5, .05), (1., 1.)))
    take('curve', custom, fit=False, tab='Heatmap')
    take('both', replace(custom, heatmap_mode='both', surface_opacity=.25), fit=False)
    take('hero', replace(soft, surface_smoothing='medium'), SLOPE, 1.36, tab='Animation', movie=6)
    s.close()


def images():
    s = Study('chest')
    take = s.take
    ct = replace(s.base, visible_labels=(), volume_visible=True)
    take('tissue', ct, FRONT, 1.32, tab='CT')
    for key in ('lung', 'bone'):
        take(key, replace(ct, volume_preset=key), fit=False)
    for k in (0, 5, 100):
        take('opacity'+str(k), replace(ct, volume_opacity=k/100), fit=False)
    for key in ('mip', 'minip'):
        take(key, replace(ct, volume_mode=key, projection_center=-200., projection_width=1800.), fit=False, tab='CT' if key == 'mip' else None)
    take('contrast', replace(ct, volume_mode='mip', projection_center=-200., projection_width=4000.), fit=False)
    for key in ('interactive', 'high'):
        take(key, replace(ct, volume_quality=key), fit=False)
    take('crop', replace(ct, crop_enabled=True, crop_bounds=(0., .5, 0., 1., 0., 1.),
                         crop_box_visible=False), fit=False, tab='Crop')
    recipe = s.data.available_fusions[0]
    fusion = replace(ct, fusion_id=recipe.fusion_id, pet_visible=True, pet_maximum=86.,
                     pet_colormap='Rainbow', volume_opacity=.05)
    take('composite', fusion, fit=False, tab='Fused image')
    take('flowmax', replace(fusion, volume_visible=False, pet_mode='mip'), fit=False)
    take('flowface', replace(fusion, volume_visible=False, pet_visible=False,
                             cut_visible=True, cap_mode='full'), TOP, 1.18)
    take('context', replace(ct, volume_opacity=.04, visible_labels=(1,)), SLOPE, 1.18)
    s.close()


def review():
    for name in ('rawpair', 'postpair', 'lab', 'fixed'):
        s = Study(name)
        if 'pair' in name:
            state = replace(s.base, visible_labels=(1,))
            s.take(name, state, FRONT, 1.12, movie=5 if name == 'postpair' else 0)
            s.take(name+'all', replace(state, visible_labels=(1, 2), label_opacities=((2, .15),)), FRONT, 1.2)
            source = s.data.heatmap_sources[-1]
            s.take(name+'map', replace(state, visible_labels=(1, 2), heatmap_source_id=source.source_id,
                                       heatmap_maximum=86.), FRONT, 1.09)
        else:
            state = replace(s.base, visible_labels=(3,))
            s.take(name+'raw', state)
            s.take(name+'open', replace(state, clip_enabled=True), (0., -1., -1.))
            s.take(name+'cap', replace(state, clip_enabled=True, cut_visible=True,
                   cut_mode='segmentation', cut_dataset_id=None), (0., -1., -1.))
            if name == 'lab':
                sphere = replace(s.base, visible_labels=(2,))
                s.take('ball', sphere, FRONT)
                s.take('ghost', replace(sphere, surface_smoothing='strong', surface_opacity=.3), SIDE)
        s.close()


def gestures():
    from piriview.three_d.interaction import RotationCenterController, SpacePanInteractorStyle

    s = Study('shells')
    state = replace(s.base, visible_labels=INSIDE)
    s.take('front', state, FRONT, 1.12)
    scene = s.scene
    camera = scene.renderer.GetActiveCamera()
    pivot = RotationCenterController(scene, s.panel.bind_rotation_center)
    view = s.interactor
    style = SpacePanInteractorStyle()
    style.SetDefaultRenderer(scene.renderer)
    view.SetInteractorStyle(style)

    def gesture(button, ctrl=0, shift=0):
        before = np.array([*camera.GetPosition(), *camera.GetFocalPoint(),
                           *camera.GetViewUp(), camera.GetParallelScale()])
        view.SetEventInformation(420, 310, ctrl, shift)
        view.InvokeEvent(button+'ButtonPressEvent')
        view.SetEventInformation(480, 340, ctrl, shift)
        view.InvokeEvent('MouseMoveEvent')
        view.InvokeEvent(button+'ButtonReleaseEvent')
        after = np.array([*camera.GetPosition(), *camera.GetFocalPoint(),
                          *camera.GetViewUp(), camera.GetParallelScale()])
        assert not np.allclose(before, after)
        print(button, ctrl, shift, (after-before).round(2))

    def character(key):
        view.SetKeyEventInformation(0, 0, key, 0, key)
        view.KeyPressEvent()
        view.CharEvent()
        view.KeyReleaseEvent()

    fork = replace(state, visible_labels=(4,))
    scene.set_state(fork)
    scene.fit(FRONT)
    scene.capture()
    character('w')
    assert scene.surfaces[4].GetProperty().GetRepresentationAsString() == 'Wireframe'
    s.take('wire', fork, FRONT, 1.1)
    character('s')
    assert scene.surfaces[4].GetProperty().GetRepresentationAsString() == 'Surface'
    scene.set_state(state)
    scene.fit(FRONT)
    camera.Zoom(1.12)
    gesture('Left')
    s.take('turn', state, fit=False)
    gesture('Middle')
    gesture('Right')
    gesture('Left', shift=1)
    gesture('Left', ctrl=1)
    gesture('Left', shift=1, ctrl=1)
    view.SetKeyEventInformation(0, 0, ' ', 0, 'space')
    view.InvokeEvent('KeyPressEvent')
    assert style.space_down
    gesture('Left')
    view.InvokeEvent('KeyReleaseEvent')
    scene.fit(FRONT)
    scene.capture()
    style.picked = lambda point: pivot.set_center(point) if point is not None else None
    style.arm_pick()
    view.SetEventInformation(420, 310, 0, 0)
    view.InvokeEvent('LeftButtonPressEvent')
    view.InvokeEvent('LeftButtonReleaseEvent')
    assert not style.pick_armed
    s.take('pivot', state, fit=False, tab='Animation')
    pivot.reset()
    pivot.close()
    s.close()


if __name__ == '__main__':
    app = QApplication([])
    root = Path(sys.argv[1]).resolve()
    capture.output = root/'raw'
    for fn in (objects, images, review, gestures):
        if len(sys.argv) < 3 or fn.__name__ in sys.argv or '--all' in sys.argv:
            fn()
