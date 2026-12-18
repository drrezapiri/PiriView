"""Child-only native-axis CT box; emits SceneState, never owns scene settings."""
from dataclasses import replace
import vtk
from vtk.util.numpy_support import vtk_to_numpy

from piriview.three_d.backend_vtk import matrix4
from piriview.three_d.cropping import (crop_fractions_from_world,
                                     interactive_crop_supported, native_crop_bounds)


def crop_box_should_be_visible(state):
    """Show handles for either CT or the mask-restricted heatmap crop target."""
    return bool(state.crop_enabled and state.crop_box_visible
                and (state.volume_visible or state.heatmap_volume_enabled))


class CropBoxWidget:
    def __init__(self, scene, interactor, changed):
        self.scene = scene
        self.changed = changed
        self.supported = interactive_crop_supported(scene.data.image_affine)
        self.representation = vtk.vtkBoxRepresentation()
        self.representation.SetPlaceFactor(1.)
        self.representation.GetOutlineProperty().SetColor(1., .8, .15)
        self.widget = vtk.vtkBoxWidget2()
        self.widget.SetRepresentation(self.representation)
        self.widget.SetInteractor(interactor)
        self.widget.SetDefaultRenderer(scene.renderer)
        self.widget.RotationEnabledOff(); self.widget.TranslationEnabledOff()
        self.widget.ScalingEnabledOff(); self.widget.MoveFacesEnabledOn()
        self.observer = self.widget.AddObserver(vtk.vtkCommand.EndInteractionEvent, self._commit)
        self.sync(scene.state)

    def sync(self, state):
        self.widget.SetEnabled(bool(self.supported and crop_box_should_be_visible(state)))
        # Place in the native lattice, then transform once, as for the CT actor.
        self.representation.PlaceWidget(native_crop_bounds(self.scene.data.image_values.shape, state.crop_bounds))
        transform = vtk.vtkTransform(); transform.SetMatrix(matrix4(self.scene.data.image_affine))
        self.representation.SetTransform(transform)

    def _commit(self, *_):
        poly = vtk.vtkPolyData(); self.representation.GetPolyData(poly)
        try:
            bounds = crop_fractions_from_world(vtk_to_numpy(poly.GetPoints().GetData())[:8],
                self.scene.data.image_affine, self.scene.data.image_values.shape)
        except ValueError:
            self.sync(self.scene.state)
            return
        self.changed(replace(self.scene.state, crop_bounds=bounds))

    def close(self):
        self.widget.Off(); self.widget.RemoveObserver(self.observer)
        self.widget.SetInteractor(None)
