from dataclasses import replace
from threading import Event
from types import SimpleNamespace

import numpy as np
import pytest

from piriview.three_d.heatmap_budget import HeatmapBudget
from piriview.three_d.heatmap_volume import build_heatmap_grid
from piriview.three_d.models import SceneState
from test_import_ui import app
from test_three_d_heatmap_volume import volume_data

MiB = 1024**2


def test_native_above_old_extent():
    mask = np.zeros((512,256,256), np.uint8)
    mask[0,0,0] = mask[-1,-1,-1] = 1
    source = SimpleNamespace(affine=np.eye(4), values=np.broadcast_to(np.float32(2),mask.shape))
    grid = build_heatmap_grid(mask, np.eye(4), (1,), source,
                              budget=HeatmapBudget(512*MiB,384*MiB,1024))
    assert grid.values.shape == (514,258,258) and grid.factor == 1
    assert grid.values[1,1,1] == grid.values[-2,-2,-2] == 1 and grid.sample_count == 2


def test_budget_low_memory_axis_limit_and_original_refusal():
    budget = HeatmapBudget(1024*MiB,512*MiB,40)
    assert budget.grid((120,80,4),'automatic') == (4,(32,22,3))
    assert budget.grid((96,80,4),'automatic') == (3,(34,29,4))
    for resource in (HeatmapBudget(100,512*MiB,128), HeatmapBudget(1024*MiB,100,128),budget):
        with pytest.raises(ValueError, match='available'):
            resource.grid((120,80,4),'original')
    with pytest.raises(ValueError, match='available'):
        HeatmapBudget(10,10,32).grid((65,65,65),'automatic')


def test_peak_support_and_physical_location():
    mask = np.zeros((16,16,20),np.uint8)
    mask[1,2,1:19] = mask[-1,-1,-1] = 1
    values = np.full(mask.shape,5000.,np.float32)
    values[mask==1] = -4
    values[1,2,8] = 220
    values[-1,-1,-1] = 0
    affine = np.array([[0,2,.2,-10],[-.8,0,0,20],[0,0,1.5,-14],[0,0,0,1.]])
    grid = build_heatmap_grid(mask,affine,(1,),SimpleNamespace(values=values,affine=affine),resolution='low')
    assert grid.factor == 4 and grid.sample_count == 19
    assert grid.minimum == -4 and grid.maximum == 220
    assert grid.values[1,1,2] == 2
    assert grid.values[-2,-2,-2] == pytest.approx(grid.encode(0))
    assert np.count_nonzero(grid.values) == 6
    np.testing.assert_allclose(grid.affine @ [1,1,1,1], affine @ [2.5,3.5,2.5,1])
    assert values[0,0,0] == 5000 and mask.sum() == 19


def test_interrupted_calculation_and_persisted_choice(app):
    from piriview.ui.three_d_scene import ThreeDSceneControls
    data = volume_data()
    cancel = Event()
    stages = []
    def progress(phase, completed, total):
        stages.append(phase)
        if phase == 'Sampling selected voxels':
            cancel.set()
    with pytest.raises(ValueError, match='cancelled'):
        build_heatmap_grid(data.mask_values,data.mask_affine,(7,),data.heatmap_for_state(data.state),
                           cancel=cancel,progress=progress)
    assert 'Finding selected bounds' in stages
    controls = ThreeDSceneControls(data)
    states = []
    controls.changed.connect(states.append)
    controls.heatmap_resolution.setCurrentIndex(controls.heatmap_resolution.findData('balanced'))
    assert states[-1].heatmap_resolution == 'balanced'
    payload = states[-1].to_dict()
    assert SceneState.from_dict(payload) == states[-1]
    del payload['heatmap_resolution']
    assert SceneState.from_dict(payload).heatmap_resolution == 'automatic'
    with pytest.raises(ValueError,match='resolution'):
        replace(data.state,heatmap_resolution='unknown')


def test_package_cancellation_leaves_no_loadable_manifest(tmp_path):
    from piriview.three_d.package import write_scene
    cancel = Event()
    def stop(*args):
        cancel.set()
    with pytest.raises(ValueError,match='cancelled'):
        write_scene(tmp_path, volume_data(), cancel=cancel, progress=stop)
    assert not (tmp_path/'scene.json').exists()


def test_driver_rejection_restores_previous_binding():
    vtk = pytest.importorskip('vtk')
    from piriview.three_d.backend_vtk import PatientScene
    from test_three_d_heatmap_volume import fake_window
    window = fake_window()
    scene = PatientScene(window, volume_data())
    original = scene.state
    grid = scene._heatmap_grid
    mapper = scene.heatmap_volumes
    def fail_once():
        window.Render = lambda: None
        vtk.vtkOutputWindow.GetInstance().InvokeEvent('ErrorEvent')
    window.Render = fail_once
    try:
        with pytest.raises(ValueError, match='graphics driver'):
            scene.set_state(replace(original, heatmap_resolution='low'))
        assert scene.state == original and scene._heatmap_grid is grid
        assert scene.heatmap_volumes is mapper and scene.renderer.HasViewProp(mapper.actor)
    finally:
        scene.close()
