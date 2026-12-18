import numpy as np
import pytest

from piriview.three_d.video import VideoExportCancelled, export_rotation_video


class Camera:
    def __init__(self):
        self.position=(1.,2.,3.); self.focus=(0.,0.,0.); self.up=(0.,0.,1.)
        self.parallel=1; self.scale=4.; self.angle=30.; self.turns=[]; self.turn_focus=[]
    def GetPosition(self): return self.position
    def GetFocalPoint(self): return self.focus
    def GetViewUp(self): return self.up
    def GetParallelProjection(self): return self.parallel
    def GetParallelScale(self): return self.scale
    def GetViewAngle(self): return self.angle
    def SetPosition(self,*v): self.position=v
    def SetFocalPoint(self,*v): self.focus=v
    def SetViewUp(self,*v): self.up=v
    def SetParallelProjection(self,v): self.parallel=v
    def SetParallelScale(self,v): self.scale=v
    def SetViewAngle(self,v): self.angle=v
    def Azimuth(self,v):
        self.turns.append(v); self.turn_focus.append(self.focus); self.position=(99.,99.,99.)


class Renderer:
    def __init__(self): self.camera=Camera()
    def GetActiveCamera(self): return self.camera
    def ResetCameraClippingRange(self): pass


class Window:
    def __init__(self): self.size=(8,6); self.renders=0
    def GetSize(self): return self.size
    def SetSize(self,*size): self.size=tuple(size)
    def Render(self): self.renders += 1


class Scene:
    def __init__(self): self.renderer=Renderer(); self.window=Window(); self.captures=0
    def capture(self):
        self.captures += 1
        w,h=self.window.GetSize(); return np.full((h,w,3),self.captures,dtype=np.uint8)


class Sink:
    def __init__(self): self.chunks=[]
    def write(self, chunk): self.chunks.append(chunk)
    def close(self): pass


class Process:
    def __init__(self, command):
        self.stdin=Sink(); self.written=self.stdin; self.stderr=None; self.returncode=0; self.command=command
        open(command[-1], 'wb').close()
    def communicate(self): return b'',b''
    def terminate(self): self.returncode=-15
    def kill(self): self.returncode=-9
    def wait(self, timeout=None): return self.returncode


def test_mp4_orbit_has_evenly_spaced_frames_and_restores_camera(monkeypatch,tmp_path):
    import piriview.three_d.video as module
    processes=[]
    monkeypatch.setattr(module,'_ffmpeg_executable',lambda:'ffmpeg')
    monkeypatch.setattr(module.subprocess,'Popen',lambda command,**_: processes.append(Process(command)) or processes[-1])
    scene=Scene(); original=scene.renderer.camera.position; progress=[]
    output=export_rotation_video(scene,tmp_path/'orbit',duration=1,fps=5,direction=-1,
        center=(7.,8.,9.),
        size=(11,9),progress=lambda done,total:progress.append((done,total)))
    assert output.name=='orbit.mp4' and output.exists() and scene.captures==5
    assert len(processes[0].written.chunks)==5 and all(len(x)==10*8*3 for x in processes[0].written.chunks)
    assert scene.renderer.camera.turns==[-72.]*5 and scene.renderer.camera.position==original
    assert scene.renderer.camera.turn_focus==[(7.,8.,9.)]*5
    assert scene.window.size==(8,6) and progress[-1]==(5,5)


def test_cancel_removes_partial_video_and_restores_view(monkeypatch,tmp_path):
    import piriview.three_d.video as module
    monkeypatch.setattr(module,'_ffmpeg_executable',lambda:'ffmpeg')
    monkeypatch.setattr(module.subprocess,'Popen',lambda command,**_:Process(command))
    scene=Scene()
    with pytest.raises(VideoExportCancelled):
        export_rotation_video(scene,tmp_path/'cancel.mp4',duration=1,fps=5,
                              cancelled=lambda: scene.captures >= 1)
    assert not (tmp_path/'cancel.mp4').exists()
    assert scene.window.size==(8,6) and scene.renderer.camera.position==(1.,2.,3.)


def test_rotation_center_preserves_camera_vector_and_space_pan_precedence():
    vtk = pytest.importorskip('vtk')
    from piriview.three_d.interaction import (SpacePanInteractorStyle, left_drag_mode,
                                             set_camera_rotation_center)
    camera = Camera(); vector = np.subtract(camera.position, camera.focus)
    assert set_camera_rotation_center(camera, (9., 8., 7.)) == (9., 8., 7.)
    np.testing.assert_allclose(np.subtract(camera.position, camera.focus), vector)
    assert left_drag_mode(True, True) == 'pan'
    assert left_drag_mode(False, True) == 'pick'
    assert left_drag_mode(False, False) == 'rotate'
    style = SpacePanInteractorStyle(); style.arm_pick(True)
    assert isinstance(style, vtk.vtkInteractorStyleTrackballCamera) and style.pick_armed


def test_rotation_center_controller_marker_and_reset():
    vtk = pytest.importorskip('vtk')
    from types import SimpleNamespace
    from piriview.three_d.interaction import RotationCenterController
    renderer = vtk.vtkRenderer(); window = SimpleNamespace(Render=lambda: None)
    actor = vtk.vtkActor(); actor.SetMapper(vtk.vtkPolyDataMapper())
    renderer.AddActor(actor); renderer.GetActiveCamera().SetFocalPoint(1., 2., 3.)
    scene = SimpleNamespace(renderer=renderer, window=window)
    changes = []; center = RotationCenterController(scene, lambda *value: changes.append(value))
    try:
        center.set_center((4., 5., 6.), 'Picked center')
        assert center.marker.GetVisibility() and center.center == (4., 5., 6.)
        center.reset()
        assert not center.marker.GetVisibility() and center.center == (1., 2., 3.)
        assert changes[-1][1] == 'Scene center'
    finally:
        center.close()
