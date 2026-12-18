"""Pinned VTK simultaneous compositing; source grids and affines stay separate."""
import numpy as np
import vtk
from piriview.core.display import PetColormap
from piriview.rendering.pet import pet_colormap_rgb
from piriview.three_d.backend_vtk import image_data, matrix4, ct_volume_property, volume_property
from piriview.three_d.scalar_vtk import display_property, masked_texture
from piriview.three_d.heatmap_budget import HeatmapBudget
from piriview.three_d.volume import CT_VOLUME_SAMPLE_DISTANCE


def pet_property(state):
    colors = vtk.vtkColorTransferFunction()
    rgb = pet_colormap_rgb(np.arange(256, dtype=np.uint8)[None, :], PetColormap(state.pet_colormap))[0]/255.
    for value, color in zip(np.linspace(state.pet_minimum, state.pet_maximum, 256), rgb):
        colors.AddRGBPoint(value, *color)
    alpha = vtk.vtkPiecewiseFunction()
    alpha.AddPoint(state.pet_minimum, 0. if state.pet_mode == 'composite' else state.pet_opacity)
    alpha.AddPoint(state.pet_maximum, state.pet_opacity)
    prop = vtk.vtkVolumeProperty(); prop.SetColor(colors); prop.SetScalarOpacity(alpha)
    prop.SetInterpolationTypeToLinear(); prop.ShadeOff()
    return prop


class FusionVolumes:
    def __init__(self, renderer, data, fusion, ct_image=None, pet_image=None):
        self.renderer = renderer
        self.mapper = vtk.vtkGPUVolumeRayCastMapper()
        self.mapper.AutoAdjustSampleDistancesOff(); self.mapper.SetBlendModeToComposite()
        self.actor = vtk.vtkMultiVolume(); self.actor.SetMapper(self.mapper)
        # VTK's first input transform is unreliable in this pinned multi-volume
        # path. Keep port 0 inert and put both physical sources on later ports.
        # Anchor the tiny reference near CT, avoiding an origin-expanding box.
        affine = np.eye(4); affine[:3, 3] = data.image_affine[:3, 3]
        self.reference = self._add(0, image_data(np.zeros((2,2,2), np.float32)), affine,
                                   volume_property((0,0,0), 0, 1, 0))
        window = renderer.GetRenderWindow()
        if ct_image is None:
            ct_image = image_data(data.image_values, borrow=not data.image_values.flags.writeable, window=window,
                                  other_layer_bytes=fusion.pet.values.nbytes)
        if masked_texture(ct_image):
            # A single CT actor may already own this encoded texture. Account
            # for the other input before allocating its simultaneous mapper.
            budget = HeatmapBudget.current(window, layer_bytes=fusion.pet.values.nbytes)
            if ct_image.GetNumberOfPoints() * ct_image.GetScalarSize() > budget.texture_bytes:
                raise ValueError('Masked CT and overlay exceed the simultaneous display memory budget')
        self.ct = self._add(1, ct_image, data.image_affine, ct_volume_property('soft_tissue', .35))
        self.pet_image = pet_image if pet_image is not None else image_data(
            fusion.pet.values, borrow=not fusion.pet.values.flags.writeable, window=window,
            other_layer_bytes=data.image_values.nbytes)
        self.pet = self._add(2, self.pet_image, fusion.pet.affine, pet_property(data.state))
        self.property_key = None
        # VTK 9.5.2 ShadingMultipleInputs: CT texture coordinates already include
        # cell-to-point conversion, so normalized crop fractions retain voxel faces.
        # Skip CT samples only; PET and the single shared clip plane are unaffected.
        assignment = ('texPos = (in_cellToPoint[2] * in_inverseTextureDatasetMatrix[2] * in_inverseVolumeMatrix[2] *\n'
            '        in_volumeMatrix[0] * in_textureDatasetMatrix[0] * vec4(g_dataPos.xyz, 1.0)).xyz;')
        shader = self.actor.GetShaderProperty()
        shader.GetFragmentCustomUniforms().SetUniform3f('pvCropMin', (0.,0.,0.))
        shader.GetFragmentCustomUniforms().SetUniform3f('pvCropMax', (1.,1.,1.))
        shader.AddFragmentShaderReplacement(assignment, False, assignment +
            '\n if (any(lessThan(texPos, pvCropMin)) || any(greaterThan(texPos, pvCropMax))) texPos = vec3(-1.0);', False)
        renderer.AddVolume(self.actor)

    def _add(self, port, image, affine, prop):
        layer = vtk.vtkVolume(); layer.SetUserMatrix(matrix4(affine)); layer.SetProperty(display_property(image, prop))
        self.mapper.SetInputDataObject(port, image); self.actor.SetVolume(layer, port)
        return layer

    def sync(self, state, clip, interactive=False):
        key = (state.volume_preset, state.volume_opacity, state.pet_minimum, state.pet_maximum,
               state.pet_colormap, state.pet_opacity)
        if key != self.property_key:
            ct_image = self.mapper.GetInputDataObject(1, 0)
            self.ct.SetProperty(display_property(ct_image, ct_volume_property(state.volume_preset, state.volume_opacity)))
            self.pet.SetProperty(display_property(self.pet_image, pet_property(state)))
            self.property_key = key
        self.actor.SetVisibility(state.pet_visible and state.volume_visible)
        self.mapper.SetSampleDistance(2. if interactive else CT_VOLUME_SAMPLE_DISTANCE[state.volume_quality])
        self.mapper.RemoveAllClippingPlanes()
        if state.clip_enabled:
            self.mapper.AddClippingPlane(clip)
        bounds = state.crop_bounds if state.crop_enabled else (0.,1.,0.,1.,0.,1.)
        uniforms = self.actor.GetShaderProperty().GetFragmentCustomUniforms()
        uniforms.SetUniform3f('pvCropMin', tuple(bounds[::2]))
        uniforms.SetUniform3f('pvCropMax', tuple(bounds[1::2]))

    def close(self):
        self.renderer.RemoveVolume(self.actor)
