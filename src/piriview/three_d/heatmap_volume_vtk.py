"""Simultaneous heatmap/CT/PET compositing on pinned VTK 9.5.2.

One ray traversal owns depth for all visible volumes. Port zero stays inert,
as in the tested dev57 affine workaround. Only CT and heatmap share CT cropping;
PET retains its existing independent footprint. All share the oblique half-space.
"""
from dataclasses import replace
import numpy as np
import vtk

from piriview.three_d.backend_vtk import image_data, matrix4, ct_volume_property, heatmap_lookup_table, volume_property
from piriview.three_d.fusion_vtk import pet_property
from piriview.three_d.scalar_vtk import display_property
from piriview.three_d.volume import CT_VOLUME_SAMPLE_DISTANCE


def heatmap_property(grid, state):
    table = heatmap_lookup_table(state.heatmap_colormap)
    colors = vtk.vtkColorTransferFunction(); alpha = vtk.vtkPiecewiseFunction()
    # Include the transparent sentinel in BOTH transfer-function domains. VTK's
    # multi-input LUT otherwise renders a constant supported field black.
    colors.AddRGBPoint(0., *table.GetTableValue(0)[:3])
    # Keep a wide reserved transparent interval: missing support cannot acquire
    # opacity through GPU transfer-table interpolation, even for negative data.
    alpha.AddPoint(0., 0.); alpha.AddPoint(.99, 0.)
    values = np.unique(np.r_[np.linspace(grid.minimum, grid.maximum, 512),
                             np.clip([state.heatmap_minimum, state.heatmap_maximum], grid.minimum, grid.maximum)])
    points = (((0., 0.), (1., 1.)) if state.heatmap_curve == 'linear' else
              ((0., 1.), (1., 1.)) if state.heatmap_curve == 'uniform' else
              state.heatmap_opacity_points)
    xs, ys = np.asarray(points, dtype=float).T
    for value in values:
        t = float(np.clip((value-state.heatmap_minimum)/(state.heatmap_maximum-state.heatmap_minimum), 0, 1))
        color = table.GetTableValue(round(t*255))[:3]
        encoded = float(grid.encode(value))
        colors.AddRGBPoint(encoded, *color)
        alpha.AddPoint(encoded, state.heatmap_opacity * float(np.interp(t, xs, ys)))
    prop = vtk.vtkVolumeProperty(); prop.SetColor(colors); prop.SetScalarOpacity(alpha)
    prop.SetInterpolationTypeToNearest(); prop.ShadeOff(); prop.SetScalarOpacityUnitDistance(1.)
    return prop


def texture_position(index):
    return (f'(in_cellToPoint[{index}] * in_inverseTextureDatasetMatrix[{index}] * in_inverseVolumeMatrix[{index}] *\n'
            '        in_volumeMatrix[0] * in_textureDatasetMatrix[0] * vec4(g_dataPos.xyz, 1.0)).xyz')


class HeatmapVolumes:
    def __init__(self, renderer, data, fusion, grid, ct_image=None, pet_image=None):
        self.renderer = renderer; self.grid = grid
        self.mapper = vtk.vtkGPUVolumeRayCastMapper()
        self.mapper.AutoAdjustSampleDistancesOff(); self.mapper.SetBlendModeToComposite()
        self.actor = vtk.vtkMultiVolume(); self.actor.SetMapper(self.mapper)
        self.layers = []
        affine = np.eye(4); affine[:3, 3] = grid.affine[:3, 3]
        self.dummy = dummy = image_data(np.zeros((2,2,2), np.float32))
        self._add(dummy, affine, volume_property((0,0,0), 0, 1, 0))
        self.window = renderer.GetRenderWindow()
        self.ct = None
        if data.image_values is not None:
            self.ct = self._add((ct_image or image_data(data.image_values, borrow=True, window=self.window))
                                if data.state.volume_visible or data.state.crop_enabled else dummy,
                                data.image_affine, ct_volume_property('soft_tissue', 0.))
        self.heatmap = self._add(image_data(grid.values, borrow=True), grid.affine, heatmap_property(grid, data.state))
        self.pet = None
        if fusion is not None:
            self.pet = self._add((pet_image or image_data(fusion.pet.values, borrow=True, window=self.window))
                                 if data.state.pet_visible else dummy,
                                 fusion.pet.affine, pet_property(data.state))
        self.ct_active = bool(data.state.volume_visible or data.state.crop_enabled)
        self.pet_active = bool(data.state.pet_visible)
        self.property_key = None
        if self.ct is not None:
            # VTK indices include the global bbox before the input-port indices.
            # Test against CT coordinates BEFORE invalidating the active texPos.
            shader = self.actor.GetShaderProperty()
            uniforms = shader.GetFragmentCustomUniforms()
            uniforms.SetUniform3f('pvCropMin', (0.,0.,0.)); uniforms.SetUniform3f('pvCropMax', (1.,1.,1.))
            uniforms.SetUniformi('pvCropEnabled', 0)
            for index in (2, 3):  # CT and heatmap, never PET
                assignment = 'texPos = ' + texture_position(index) + ';'
                shader.AddFragmentShaderReplacement(assignment, False, assignment +
                    '\n if (pvCropEnabled != 0) { vec3 pvCT = ' + texture_position(2) + ';\n'
                    'if (any(lessThan(pvCT, pvCropMin)) || any(greaterThan(pvCT, pvCropMax))) texPos = vec3(-1.0); }', False)
        renderer.AddVolume(self.actor)

    def _add(self, image, affine, prop):
        port = len(self.layers)
        layer = vtk.vtkVolume(); layer.SetUserMatrix(matrix4(affine)); layer.SetProperty(display_property(image, prop))
        self.mapper.SetInputDataObject(port, image); self.actor.SetVolume(layer, port)
        self.layers.append(layer)
        return layer

    def active_image(self, layer):
        if layer is None:
            return None
        image = self.mapper.GetInputDataObject(self.layers.index(layer), 0)
        return None if image is self.dummy else image

    def set_visible_inputs(self, data, fusion):
        ct_active = bool(data.state.volume_visible or data.state.crop_enabled)
        pet_active = bool(data.state.pet_visible)
        updates = []
        if self.ct is not None and self.ct_active != ct_active:
            updates.append((self.ct, image_data(data.image_values, borrow=True, window=self.window) if ct_active else self.dummy))
        if self.pet is not None and self.pet_active != pet_active:
            updates.append((self.pet, image_data(fusion.pet.values, borrow=True, window=self.window) if pet_active else self.dummy))
        for layer, image in updates:
            self.mapper.SetInputDataObject(self.layers.index(layer), image)
            self.property_key = None
        self.ct_active, self.pet_active = ct_active, pet_active

    def sync(self, state, clip, interactive=False):
        key = (state.volume_visible, state.volume_preset, state.volume_opacity, state.pet_visible,
               state.pet_minimum, state.pet_maximum, state.pet_colormap, state.pet_opacity,
               state.heatmap_minimum, state.heatmap_maximum, state.heatmap_colormap,
               state.heatmap_opacity, state.heatmap_curve, state.heatmap_opacity_points)
        if key != self.property_key:
            if self.ct is not None:
                image = self.mapper.GetInputDataObject(self.layers.index(self.ct), 0)
                prop = ct_volume_property(state.volume_preset, state.volume_opacity if state.volume_visible else 0.)
                self.ct.SetProperty(display_property(image, prop))
            if self.pet is not None:
                image = self.mapper.GetInputDataObject(self.layers.index(self.pet), 0)
                prop = pet_property(replace(state, pet_opacity=state.pet_opacity if state.pet_visible else 0.))
                self.pet.SetProperty(display_property(image, prop))
            self.heatmap.SetProperty(heatmap_property(self.grid, state))
            self.property_key = key
        self.actor.SetVisibility(state.heatmap_volume_enabled)
        self.mapper.SetSampleDistance(2. if interactive else CT_VOLUME_SAMPLE_DISTANCE[state.volume_quality])
        self.mapper.RemoveAllClippingPlanes()
        if state.clip_enabled:
            self.mapper.AddClippingPlane(clip)
        if self.ct is not None:
            uniforms = self.actor.GetShaderProperty().GetFragmentCustomUniforms()
            uniforms.SetUniformi('pvCropEnabled', int(state.crop_enabled))
            uniforms.SetUniform3f('pvCropMin', tuple(state.crop_bounds[::2]))
            uniforms.SetUniform3f('pvCropMax', tuple(state.crop_bounds[1::2]))

    def close(self):
        self.actor.SetVisibility(False)
        self.renderer.RemoveVolume(self.actor)
