"""Child-only oblique manipulator; emits physical intentions during interaction."""
import vtk
from piriview.three_d.geometry import grid_bounds
from piriview.three_d.oblique import oblique_plane, state_from_plane


class ObliquePlaneWidget:
    def __init__(self, scene, interactor, start, changed, finish):
        self.scene, self.changed, self.finish = scene, changed, finish
        self.dragging = False
        self.rep = vtk.vtkImplicitPlaneRepresentation()
        self.rep.SetPlaceFactor(1.)
        self.rep.OutlineTranslationOff(); self.rep.ScaleEnabledOff()
        self.rep.DrawPlaneOff(); self.rep.TubingOn()
        self.rep.OutsideBoundsOn(); self.rep.ConstrainToWidgetBoundsOff()
        self.rep.GetNormalProperty().SetColor(.1,.85,1.)
        self.rep.GetOutlineProperty().SetColor(.1,.85,1.)
        self.widget = vtk.vtkImplicitPlaneWidget2()
        self.widget.SetRepresentation(self.rep); self.widget.SetInteractor(interactor)
        self.widget.SetDefaultRenderer(scene.renderer)
        self.observers = [self.widget.AddObserver(vtk.vtkCommand.StartInteractionEvent, lambda *_: self._start(start)),
            self.widget.AddObserver(vtk.vtkCommand.InteractionEvent, self._move),
            self.widget.AddObserver(vtk.vtkCommand.EndInteractionEvent, self._end)]
        self.sync(scene.state)

    def _geometry(self):
        image = self.scene.state.cut_mode == 'image'
        return ((self.scene.data.image_values.shape, self.scene.data.image_affine) if image else
                (self.scene.data.mask_values.shape, self.scene.data.mask_affine))

    def sync(self, state):
        if self.dragging:
            return
        shape, affine = self._geometry()
        self.rep.PlaceWidget(grid_bounds(shape, affine, voxel_faces=True))
        plane = oblique_plane(shape, affine, state, max_size=2)
        self.rep.SetOrigin(plane.origin); self.rep.SetNormal(plane.normal)
        self.widget.SetEnabled(state.cut_handles and (state.clip_enabled or state.cut_visible))

    def _start(self, callback):
        self.dragging = True; callback()

    def _move(self, *_):
        shape, affine = self._geometry()
        state = state_from_plane(shape, affine, self.scene.state, self.rep.GetOrigin(), self.rep.GetNormal())
        self.changed(state)

    def _end(self, *_):
        self._move(); self.dragging = False; self.finish(); self.sync(self.scene.state)

    def close(self):
        self.widget.Off()
        for observer in self.observers:
            self.widget.RemoveObserver(observer)
        self.widget.SetInteractor(None)
