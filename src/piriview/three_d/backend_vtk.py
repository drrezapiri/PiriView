"""VTK adapter imported only inside the renderer child or explicit backend tests.

Input grids keep unit VTK index coordinates. An explicit actor affine carries
the complete index-to-LPS transform, including anisotropy, rotation and shear.
"""
import numpy as np
import vtk
from dataclasses import replace
from vtk.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray, vtk_to_numpy

from piriview.three_d.scalar_vtk import image_data, masked_texture, display_property
from piriview.three_d.geometry import transform_points
from piriview.three_d.cutaway import plane_equation, sampled_plane_labels
from piriview.three_d.volume import CT_VOLUME_PRESET_BY_KEY, CT_VOLUME_SAMPLE_DISTANCE
from piriview.three_d.cropping import native_crop_bounds


SURFACE_SMOOTHING_SETTINGS = {
    "off": None,
    "light": (8, .12),
    "medium": (16, .08),
    "strong": (28, .04),
}


def matrix4(affine):
    matrix = vtk.vtkMatrix4x4()
    for row in range(4):
        for column in range(4):
            matrix.SetElement(row, column, float(affine[row, column]))
    return matrix


def volume_property(color, low, high, opacity):
    colors = vtk.vtkColorTransferFunction()
    colors.AddRGBPoint(low, *color)
    colors.AddRGBPoint(high, *color)
    alpha = vtk.vtkPiecewiseFunction()
    alpha.AddPoint(low, 0.)
    alpha.AddPoint(high, opacity)
    prop = vtk.vtkVolumeProperty()
    prop.SetColor(colors)
    prop.SetScalarOpacity(alpha)
    prop.SetInterpolationTypeToLinear()
    prop.ShadeOff()
    return prop


def ct_volume_property(preset_key, opacity):
    """Build one display-only CT transfer function from a typed preset."""
    try:
        preset = CT_VOLUME_PRESET_BY_KEY[preset_key]
    except KeyError as error:
        raise ValueError("Unknown CT volume preset") from error
    if type(opacity) not in (int, float) or not 0 <= opacity <= 1:
        raise ValueError("Invalid CT volume opacity")
    colors = vtk.vtkColorTransferFunction()
    for value, color in preset.colors:
        colors.AddRGBPoint(value, *color)
    alpha = vtk.vtkPiecewiseFunction()
    for value, value_opacity in preset.opacities:
        alpha.AddPoint(value, value_opacity * opacity)
    prop = vtk.vtkVolumeProperty()
    prop.SetColor(colors); prop.SetScalarOpacity(alpha)
    prop.SetInterpolationTypeToLinear(); prop.ShadeOn()
    prop.SetAmbient(.18); prop.SetDiffuse(.72); prop.SetSpecular(.12); prop.SetSpecularPower(12.)
    prop.SetScalarOpacityUnitDistance(1.)
    return prop


def patient_volume_property(state):
    if state.volume_mode == 'composite':
        return ct_volume_property(state.volume_preset, state.volume_opacity)
    # Project original scalar extrema before grayscale mapping. Composite tissue
    # opacity must not hide low/high values in a projection (especially MinIP).
    low = state.projection_center - state.projection_width / 2
    high = state.projection_center + state.projection_width / 2
    colors = vtk.vtkColorTransferFunction()
    colors.AddRGBPoint(low, 0., 0., 0.); colors.AddRGBPoint(high, 1., 1., 1.)
    alpha = vtk.vtkPiecewiseFunction()
    alpha.AddPoint(low, state.volume_opacity); alpha.AddPoint(high, state.volume_opacity)
    prop = vtk.vtkVolumeProperty()
    prop.SetColor(colors); prop.SetScalarOpacity(alpha)
    prop.SetInterpolationTypeToLinear(); prop.ShadeOff()
    return prop


def surface_polydata(mask, affine, smoothing="off", decimation=0.):
    """Build a derived physical mesh; the supplied mask is never modified."""
    if smoothing not in SURFACE_SMOOTHING_SETTINGS:
        raise ValueError("Unknown 3D surface smoothing")
    if type(decimation) not in (int, float) or not 0 <= decimation <= .9:
        raise ValueError("Invalid 3D surface decimation")
    # Pad so single voxels, shells and objects touching boundaries stay closed.
    image = image_data(np.pad((mask != 0).astype(np.uint8), 1))
    contour = vtk.vtkFlyingEdges3D()
    contour.SetInputData(image)
    contour.SetValue(0, .5)
    contour.Update()
    transform = vtk.vtkTransform()
    shifted = np.array(affine, copy=True)
    shifted[:3, 3] -= affine[:3, :3] @ np.ones(3)
    transform.SetMatrix(matrix4(shifted))
    physical = vtk.vtkTransformPolyDataFilter()
    physical.SetTransform(transform)
    physical.SetInputConnection(contour.GetOutputPort())
    physical.Update()
    result = physical.GetOutput()
    settings = SURFACE_SMOOTHING_SETTINGS[smoothing]
    if settings is not None and result.GetNumberOfPoints():
        smooth = vtk.vtkWindowedSincPolyDataFilter()
        smooth.SetInputData(result); smooth.SetNumberOfIterations(settings[0])
        smooth.SetPassBand(settings[1]); smooth.NormalizeCoordinatesOn()
        smooth.FeatureEdgeSmoothingOff(); smooth.BoundarySmoothingOff()
        smooth.NonManifoldSmoothingOn(); smooth.Update()
        result = smooth.GetOutput()
    if decimation > 0 and result.GetNumberOfPolys():
        reduce = vtk.vtkDecimatePro()
        reduce.SetInputData(result); reduce.SetTargetReduction(float(decimation))
        reduce.PreserveTopologyOn(); reduce.SplittingOff(); reduce.BoundaryVertexDeletionOff()
        reduce.Update(); result = reduce.GetOutput()
    normals = vtk.vtkPolyDataNormals()
    normals.SetInputData(result); normals.SetFeatureAngle(60.)
    normals.ConsistencyOn(); normals.AutoOrientNormalsOn(); normals.Update()
    output = vtk.vtkPolyData(); output.DeepCopy(normals.GetOutput())
    return output


def heatmap_lookup_table(colormap):
    from piriview.core.display import PetColormap
    from piriview.rendering.pet import pet_colormap_rgb
    rgb = pet_colormap_rgb(np.arange(256, dtype=np.uint8)[None, :], PetColormap(colormap))[0]
    table = vtk.vtkLookupTable(); table.SetNumberOfTableValues(256)
    for index, color in enumerate(rgb):
        table.SetTableValue(index, *(float(value) / 255 for value in color), 1.)
    table.SetNanColor(.55, .57, .6, 1.); table.Build()
    return table


def surface_actor(mask, affine, color=(.1, .9, .3), *, smoothing="off", decimation=0.,
                  scalar_source=None):
    mesh = surface_polydata(mask, affine, smoothing, decimation)
    if scalar_source is not None and mesh.GetNumberOfPoints():
        from piriview.three_d.heatmap import sample_scalar_points
        points = vtk_to_numpy(mesh.GetPoints().GetData())
        scalars = numpy_to_vtk(sample_scalar_points(scalar_source.values, scalar_source.affine, points), deep=True)
        scalars.SetName("PiriView quantitative source values")
        mesh.GetPointData().SetScalars(scalars)
    mapper = vtk.vtkPolyDataMapper()
    mapper.SetInputData(mesh)
    if scalar_source is None:
        mapper.ScalarVisibilityOff()
    else:
        mapper.ScalarVisibilityOn(); mapper.SetColorModeToMapScalars()
    actor = vtk.vtkActor()
    actor.SetMapper(mapper)
    actor.GetProperty().SetColor(*color)
    actor.GetProperty().LightingOn(); actor.GetProperty().SetInterpolationToPhong()
    actor.GetProperty().SetAmbient(.18); actor.GetProperty().SetDiffuse(.78)
    actor.GetProperty().SetSpecular(.18); actor.GetProperty().SetSpecularPower(20.)
    return actor


def image_plane(values_yx, affine, index):
    from piriview.rendering.grayscale import render_grayscale_slice
    # Grayscale texture has no alpha channel: PET blending must not control
    # geometric plane opacity. Half-voxel edges align texture texel centers.
    pixels = render_grayscale_slice(values_yx, window_center=50., window_width=400.)
    texture = vtk.vtkTexture()
    texture.SetInputData(image_data(pixels[None, ...]))
    texture.InterpolateOff()
    h, w = values_yx.shape
    points = transform_points([[-.5, -.5, index], [w-.5, -.5, index], [-.5, h-.5, index]], affine)
    plane = vtk.vtkPlaneSource()
    plane.SetOrigin(*points[0]); plane.SetPoint1(*points[1]); plane.SetPoint2(*points[2])
    mapper = vtk.vtkPolyDataMapper()
    mapper.SetInputConnection(plane.GetOutputPort())
    actor = vtk.vtkActor()
    actor.SetMapper(mapper); actor.SetTexture(texture)
    actor.GetProperty().LightingOff(); actor.GetProperty().SetOpacity(1.)
    actor.ForceOpaqueOn()
    return actor


def plane_pixels(values, orientation, index):
    """Return a display-ready source plane without resampling its grid."""
    if values.ndim != 3 or orientation not in ("axial", "coronal", "sagittal"):
        raise ValueError("A 3D cut plane needs a scalar volume and native orientation")
    limits = dict(zip(("axial", "coronal", "sagittal"), values.shape))
    if type(index) is not int or not 0 <= index < limits[orientation]:
        raise ValueError("Cut plane is outside its source")
    if orientation == "axial":
        return values[index]
    if orientation == "coronal":
        return values[::-1, index, :]
    return values[::-1, :, index]


def _plane_points(shape, affine, orientation, index):
    nz, ny, nx = shape
    if orientation == "axial":
        voxels = ((-.5, -.5, index), (nx-.5, -.5, index), (-.5, ny-.5, index))
    elif orientation == "coronal":
        voxels = ((-.5, index, nz-.5), (nx-.5, index, nz-.5), (-.5, index, -.5))
    else:
        voxels = ((index, -.5, nz-.5), (index, ny-.5, nz-.5), (index, -.5, -.5))
    return transform_points(voxels, affine)


def texture_image(pixels):
    pixels = np.asarray(pixels)
    if pixels.ndim not in (2, 3) or pixels.ndim == 3 and pixels.shape[2] not in (3, 4):
        raise ValueError("Cut-plane texture needs grayscale, RGB or RGBA pixels")
    image = vtk.vtkImageData()
    image.SetDimensions(pixels.shape[1], pixels.shape[0], 1)
    components = 1 if pixels.ndim == 2 else pixels.shape[2]
    scalars = numpy_to_vtk(np.ascontiguousarray(pixels, dtype=np.uint8).reshape(-1, components), deep=True)
    scalars.SetNumberOfComponents(components)
    image.GetPointData().SetScalars(scalars)
    return image


def texture_plane(pixels, shape, affine, orientation, index, coverage=None):
    return physical_texture_plane(pixels, _plane_points(shape, affine, orientation, index), coverage)


def physical_texture_plane(pixels, points, coverage=None):
    texture = vtk.vtkTexture()
    texture.SetInputData(texture_image(pixels)); texture.InterpolateOff()
    mapper = vtk.vtkPolyDataMapper()
    if coverage is None:
        plane = vtk.vtkPlaneSource()
        plane.SetOrigin(*points[0]); plane.SetPoint1(*points[1]); plane.SetPoint2(*points[2])
        mapper.SetInputConnection(plane.GetOutputPort())
    else:
        # Missing pixels have no polygons, not a black/transparent rectangle.
        # Opaque image cells retain correct depth even beside translucent shells.
        h, w = pixels.shape[:2]
        rows, cols = np.nonzero(coverage)
        uv = np.stack((cols, rows), axis=-1)[:, None, :] + np.array([(0, 0), (1, 0), (1, 1), (0, 1)])
        uv = uv.reshape(-1, 2) / (w, h)
        xyz = points[0] + uv[:, :1] * (points[1] - points[0]) + uv[:, 1:] * (points[2] - points[0])
        vertices = vtk.vtkPoints(); vertices.SetData(numpy_to_vtk(xyz, deep=True))
        cells = vtk.vtkCellArray()
        cells.SetData(numpy_to_vtkIdTypeArray(np.arange(0, len(xyz) + 1, 4, dtype=np.int64), deep=True),
                      numpy_to_vtkIdTypeArray(np.arange(len(xyz), dtype=np.int64), deep=True))
        mesh = vtk.vtkPolyData(); mesh.SetPoints(vertices); mesh.SetPolys(cells)
        mesh.GetPointData().SetTCoords(numpy_to_vtk(uv, deep=True))
        mapper.SetInputData(mesh)
    actor = vtk.vtkActor(); actor.SetMapper(mapper); actor.SetTexture(texture)
    actor.GetProperty().LightingOff(); actor.GetProperty().SetOpacity(1.); actor.ForceOpaqueOn()
    return actor


def grayscale_plane(values, affine, orientation, index, center, width):
    from piriview.rendering.grayscale import render_grayscale_slice
    return texture_plane(render_grayscale_slice(plane_pixels(values, orientation, index),
        window_center=center, window_width=width), values.shape, affine, orientation, index)


def label_plane(values, affine, orientation, index, labels):
    source = plane_pixels(values, orientation, index)
    rgb = np.zeros((*source.shape, 3), dtype=np.uint8)
    for label in labels:
        rgb[source == label.value] = label.color
    return texture_plane(rgb, values.shape, affine, orientation, index)


class VtkScene:
    """Disposable render replica with isolated single/multi-volume paths."""
    def __init__(self, window):
        self.window = window
        self.renderer = vtk.vtkRenderer()
        self.renderer.SetBackground(.04, .05, .07)
        self.window.AddRenderer(self.renderer)
        self.window.SetMultiSamples(0)
        self.mapper = vtk.vtkGPUVolumeRayCastMapper()
        self.mapper.SetBlendModeToComposite()
        self.mapper.AutoAdjustSampleDistancesOff()
        self.mapper.SetSampleDistance(.35)
        self.volumes = vtk.vtkMultiVolume()
        self.volumes.SetMapper(self.mapper)
        self.layers = []
        self.single_volumes = []
        self.actors = []
        self.renderer.AddVolume(self.volumes)

    def add_volume(self, values, affine, prop):
        port = len(self.layers)
        layer = vtk.vtkVolume()
        image = image_data(values, window=self.window)
        layer.SetUserMatrix(matrix4(affine)); layer.SetProperty(display_property(image, prop))
        self.mapper.SetInputDataObject(port, image)
        self.volumes.SetVolume(layer, port)
        self.layers.append(layer)
        return layer

    def add_single_volume(self, values, affine, prop, *, vtk_image=None):
        """Add one actor-transformed volume without the multi-volume proxy.

        vtkMultiVolume is retained for the explicit multi-volume diagnostic and
        later fusion work.  Its proxy render path does not preserve a registered
        volume's full non-identity affine on all supported VTK/GPU combinations,
        even though its reported world bounds do.  A direct vtkVolume does.
        """
        mapper = vtk.vtkGPUVolumeRayCastMapper()
        mapper.SetBlendModeToComposite()
        mapper.AutoAdjustSampleDistancesOff()
        mapper.SetSampleDistance(.35)
        image = vtk_image
        if image is None:
            image = image_data(values, borrow=not values.flags.writeable, window=self.window)
        mapper.SetInputData(image)
        volume = vtk.vtkVolume()
        volume.SetMapper(mapper)
        volume.SetUserMatrix(matrix4(affine))
        volume.SetProperty(display_property(image, prop))
        self.renderer.AddVolume(volume)
        self.single_volumes.append(volume)
        return volume

    def add_actor(self, actor):
        self.renderer.AddActor(actor); self.actors.append(actor)
        self.renderer.ResetCameraClippingRange()
        return actor

    def fit(self, direction=(0., -1., .65)):
        self.renderer.ResetCamera()
        camera = self.renderer.GetActiveCamera()
        focus = np.asarray(camera.GetFocalPoint())
        distance = camera.GetDistance()
        direction = np.asarray(direction, dtype=float)
        camera.SetPosition(*(focus + direction / np.linalg.norm(direction) * distance))
        camera.SetViewUp(0., 0., 1. if abs(direction[2]) < .99 else 0.)
        if abs(direction[2]) >= .99:
            camera.SetViewUp(0., 1., 0.)
        camera.ParallelProjectionOn()
        self.renderer.ResetCameraClippingRange()

    def capture(self):
        self.window.Render()
        capture = vtk.vtkWindowToImageFilter()
        capture.SetInput(self.window); capture.ReadFrontBufferOff()
        capture.SetInputBufferTypeToRGB(); capture.Update()
        image = capture.GetOutput()
        w, h, _ = image.GetDimensions()
        return vtk_to_numpy(image.GetPointData().GetScalars()).reshape(h, w, 3)[::-1].copy()

    def close(self):
        self.window.RemoveRenderer(self.renderer)
        self.window.Finalize()


class PatientScene:
    """Disposable patient-data replica assembled only inside the child."""
    def __init__(self, window, data, progress=None):
        self._progress = progress
        self._budget_key = None
        self.data = data
        self.scene = VtkScene(window)
        self.renderer = self.scene.renderer
        self.window = window
        self.labels = {label.value: label for label in data.labels}
        self.surfaces = {label.value: None for label in data.labels}
        self.volume = None
        self.fusion_volumes = None
        self.pet_volume = None
        self._fusion_id = None
        self._pet_property_key = None
        self._pet_plane_key = None
        self._pet_plane_values = None
        self.interactive = False
        self._volume_property_key = None
        self.crop_widget = None
        self.plane = None
        self._plane_key = None
        self._coverage_key = None
        self._sampled_labels = None
        self._oblique_key = None
        self._oblique_samples = None
        self._surface_key = None
        self._heatmap_display_key = None
        self.heatmap_volumes = None
        self._heatmap_grid_key = None
        self._heatmap_grid = None
        self.heatmap_legend = vtk.vtkScalarBarActor()
        self.heatmap_legend.SetVisibility(False); self.heatmap_legend.SetNumberOfLabels(5)
        self.heatmap_legend.SetLabelFormat("%.4g"); self.heatmap_legend.SetPosition(.82, .08)
        self.heatmap_legend.SetWidth(.15); self.heatmap_legend.SetHeight(.45)
        for prop in (self.heatmap_legend.GetTitleTextProperty(), self.heatmap_legend.GetLabelTextProperty()):
            prop.SetColor(.92, .94, .97); prop.SetShadow(False)
        self.renderer.AddViewProp(self.heatmap_legend)
        self.clip_plane = vtk.vtkPlane()
        self.state = data.state
        self.set_state(data.state)
        self.fit()

    def cut_plane_center(self, state=None):
        """Return the physical center of the current native or oblique cut face."""
        state = self.state if state is None else state
        affine = self.data.image_affine if state.cut_mode == 'image' else self.data.mask_affine
        values = self.data.image_values if state.cut_mode == 'image' else self.data.mask_values
        from piriview.three_d.oblique import oblique_plane
        return tuple(oblique_plane(values.shape, affine, state, max_size=2).origin)

    def set_labels(self, values):
        self.set_state(replace(self.state, visible_labels=tuple(values)))

    def set_state(self, state, *, interactive=False):
        previous = self.state
        old_grid = self._heatmap_grid, self._heatmap_grid_key, self._budget_key
        old_layers = self.heatmap_volumes
        # A driver may report texture allocation failure via VTK rather than
        # raising a Python exception. Keep one previous binding through Render.
        errors = []
        logger = vtk.vtkOutputWindow.GetInstance()
        observer = logger.AddObserver('ErrorEvent', lambda *_: errors.append(True))
        try:
            self._apply_state(state, interactive=interactive)
            if errors:
                raise ValueError('The graphics driver rejected this rendering request. '
                                 'Try a lower heatmap resolution or fewer visible image layers.')
        except (MemoryError, ValueError, RuntimeError):
            if self.state != previous or self.heatmap_volumes is not old_layers:
                if self.heatmap_volumes is not None and self.heatmap_volumes is not old_layers:
                    self.heatmap_volumes.close()
                self.heatmap_volumes = old_layers
                self._heatmap_grid, self._heatmap_grid_key, self._budget_key = old_grid
                if old_layers is not None:
                    if not self.renderer.HasViewProp(old_layers.actor):
                        self.renderer.AddVolume(old_layers.actor)
                    old_data = self.data.with_state(previous)
                    old_layers.set_visible_inputs(old_data, old_data.fusion_for_state(previous))
                self._apply_state(previous, interactive=False)
            raise
        finally:
            logger.RemoveObserver(observer)

    def _apply_state(self, state, *, interactive):
        selected = self.data.with_state(state)
        # Prepare the only large new allocation before changing any live state.
        # A rejected extent leaves the previous scene and saved intention intact.
        heatmap = selected.heatmap_for_state(state)
        fusion = selected.fusion_for_state(state)
        # Keep only the current input bindings through a mapper switch. A
        # partially covered CT can otherwise need two identical encoded grids.
        ct_image = pet_image = None
        if self.heatmap_volumes is not None:
            ct_image = self.heatmap_volumes.active_image(self.heatmap_volumes.ct)
            pet_image = self.heatmap_volumes.active_image(self.heatmap_volumes.pet)
        else:
            if self.volume is not None:
                ct_image = self.volume.GetMapper().GetInput()
            if self.fusion_volumes is not None:
                pet_image = self.fusion_volumes.pet_image
            elif self.pet_volume is not None:
                pet_image = self.pet_volume.GetMapper().GetInput()
        if selected.image_dataset_id != self.data.image_dataset_id:
            ct_image = None
        if state.fusion_id != self._fusion_id:
            pet_image = None
        if state.heatmap_volume_enabled:
            from piriview.three_d.heatmap_budget import HeatmapBudget
            from piriview.three_d.heatmap_volume import build_heatmap_grid
            from piriview.three_d.heatmap_volume_vtk import HeatmapVolumes
            ct_active = bool(state.volume_visible or state.crop_enabled)
            pet_active = bool(state.pet_visible)
            grid_key = (heatmap.source_id, state.visible_labels, state.heatmap_resolution)
            layer_key = (selected.image_dataset_id, state.fusion_id, ct_active, pet_active)
            grid = self._heatmap_grid
            if grid_key != self._heatmap_grid_key or layer_key != self._budget_key:
                layers = (selected.image_values.nbytes if ct_active and selected.image_values is not None else 0)
                layers += fusion.pet.values.nbytes if fusion and pet_active else 0
                if isinstance(self.window, vtk.vtkOpenGLRenderWindow) and not self.window.GetInitialized():
                    self.window.Render()
                budget = HeatmapBudget.current(self.window, layer_bytes=layers)
                for active, values in ((ct_active, selected.image_values),
                                       (pet_active, fusion.pet.values if fusion else None)):
                    if active and values is not None and max(values.shape) > budget.max_dimension:
                        raise ValueError(f'Visible image texture {values.shape} exceeds the graphics '
                                         f'axis limit {budget.max_dimension}. Disable that image layer or CT crop.')

                if grid is None or grid_key != self._heatmap_grid_key or (
                        budget.grid(grid.native_extent, state.heatmap_resolution)[0] != grid.factor):
                    if grid is not None:
                        budget = replace(budget, texture_bytes=budget.texture_bytes-grid.values.nbytes)
                    grid = build_heatmap_grid(selected.mask_values, selected.mask_affine, state.visible_labels, heatmap,
                        resolution=state.heatmap_resolution, budget=budget, progress=self._progress)
                # Construct the replacement before retiring the previous mapper.
                if grid is not self._heatmap_grid or self._budget_key[:2] != layer_key[:2]:
                    layers = HeatmapVolumes(self.renderer, selected, fusion, grid, ct_image, pet_image)
                    if self.heatmap_volumes is not None:
                        self.heatmap_volumes.close()
                    self.heatmap_volumes = layers
                else:
                    self.heatmap_volumes.set_visible_inputs(selected, fusion)
                self._heatmap_grid, self._heatmap_grid_key, self._budget_key = grid, grid_key, layer_key
        elif self.heatmap_volumes is not None:
            self.heatmap_volumes.close()
            self.heatmap_volumes = self._heatmap_grid = self._heatmap_grid_key = self._budget_key = None
        self.interactive = interactive
        if (state.fusion_id, selected.image_dataset_id) != (self._fusion_id, self.data.image_dataset_id):
            if self.fusion_volumes is not None:
                self.fusion_volumes.close(); self.fusion_volumes = None
            if self.pet_volume is not None:
                self.renderer.RemoveVolume(self.pet_volume)
                self.scene.single_volumes.remove(self.pet_volume); self.pet_volume = None
            self._fusion_id = state.fusion_id
            self._pet_property_key = self._pet_plane_key = None
        if selected.image_dataset_id != self.data.image_dataset_id:
            if self.volume is not None:
                self.renderer.RemoveVolume(self.volume)
                self.scene.single_volumes.remove(self.volume)
                self.volume = None
            if self.crop_widget is not None:
                self.crop_widget.close(); self.crop_widget = None
            self._volume_property_key = self._plane_key = self._coverage_key = self._oblique_key = None
            self._sampled_labels = self._oblique_samples = None
        self.data = selected
        self.state = state
        if state.heatmap_volume_enabled:
            # The composite mapper now owns all visible volume inputs.
            if self.fusion_volumes is not None:
                self.fusion_volumes.close()
                self.fusion_volumes = None
            for actor in (self.volume, self.pet_volume):
                if actor is not None:
                    self.renderer.RemoveVolume(actor)
                    self.scene.single_volumes.remove(actor)
            self.volume = self.pet_volume = None
            self._volume_property_key = self._pet_property_key = None
        visible = set(state.visible_labels)
        heatmap = self.data.heatmap_for_state(state)
        surface_heatmap = heatmap if state.heatmap_mode != 'volume' else None
        surface_key = (state.surface_smoothing, state.surface_decimation,
                       None if surface_heatmap is None else surface_heatmap.source_id)
        if surface_key != self._surface_key:
            for actor in self.surfaces.values():
                if actor is not None:
                    self.renderer.RemoveActor(actor)
            self.surfaces = {value: None for value in self.labels}
            self._surface_key = surface_key
            self._heatmap_display_key = None
        affine = self.data.image_affine if state.cut_mode == 'image' else self.data.mask_affine
        if state.cut_oblique:
            from piriview.three_d.oblique import oblique_plane
            values = self.data.image_values if state.cut_mode == 'image' else self.data.mask_values
            plane = oblique_plane(values.shape, affine, state)
            origin, normal = plane.origin, np.asarray(plane.normal) * (1 if state.keep_positive else -1)
        else:
            origin, normal = plane_equation(affine, state.cut_orientation, state.cut_index, state.keep_positive)
        self.clip_plane.SetOrigin(*origin); self.clip_plane.SetNormal(*normal)
        if state.volume_visible and self.data.image_values is None:
            raise ValueError("The CT volume source is unavailable")
        if state.volume_visible and self.volume is None and not state.heatmap_volume_enabled:
            self.volume = self.scene.add_single_volume(
                self.data.image_values, self.data.image_affine,
                patient_volume_property(state), vtk_image=ct_image)
        if self.volume is not None:
            property_key = (state.volume_mode, state.volume_preset, state.volume_opacity,
                            state.projection_center, state.projection_width)
            if property_key != self._volume_property_key:
                image = self.volume.GetMapper().GetInput()
                self.volume.SetProperty(display_property(image, patient_volume_property(state)))
                shader = self.volume.GetShaderProperty()
                shader.ClearAllFragmentShaderReplacements()
                if state.volume_mode == 'minip' and masked_texture(image):
                    # Ignore the transparent display code when reducing native
                    # ray minima. VTK uses g_skip for cropped/clipped samples.
                    shader.AddFragmentShaderReplacement('//VTK::Shading::Impl', True,
                        'g_skip = g_skip || texture3D(in_volume[0], g_dataPos).r <= 0.0;\n'
                        '//VTK::Shading::Impl', False)
                if state.volume_mode != 'composite':
                    # VTK 9.5.2 ShadingExit maps the initial extrema even if
                    # cropping skipped every sample. l_firstValue is cleared
                    # only by a retained scalar sample. Keep empty rays empty.
                    # Pinned vtkVolumeShaderComposer.h / ShadingImplementation.
                    shader.AddFragmentShaderReplacement('//VTK::Shading::Exit', True,
                        'if (l_firstValue) { discard; }\n//VTK::Shading::Exit', False)
                self._volume_property_key = property_key
            self.volume.SetVisibility(state.volume_visible and not state.pet_visible)
            mapper = self.volume.GetMapper()
            mapper.SetSampleDistance(2. if interactive else CT_VOLUME_SAMPLE_DISTANCE[state.volume_quality])
            {'composite': mapper.SetBlendModeToComposite,
             'mip': mapper.SetBlendModeToMaximumIntensity,
             'minip': mapper.SetBlendModeToMinimumIntensity}[state.volume_mode]()
            mapper.SetCropping(state.crop_enabled)
            mapper.SetCroppingRegionFlagsToSubVolume()
            mapper.SetCroppingRegionPlanes(native_crop_bounds(self.data.image_values.shape, state.crop_bounds))
            mapper.RemoveAllClippingPlanes()
            if state.clip_enabled and state.volume_visible:
                mapper.AddClippingPlane(self.clip_plane)
        if fusion is not None and not state.heatmap_volume_enabled:
            from piriview.three_d.fusion_vtk import FusionVolumes, pet_property
            if state.pet_visible and state.volume_visible and self.fusion_volumes is None:
                self.fusion_volumes = FusionVolumes(self.renderer, self.data, fusion, self.volume.GetMapper().GetInput(),
                    pet_image)
            if self.fusion_volumes is not None:
                self.fusion_volumes.sync(state, self.clip_plane, interactive)
            if state.pet_visible and not state.volume_visible and self.pet_volume is None:
                self.pet_volume = self.scene.add_single_volume(fusion.pet.values, fusion.pet.affine, pet_property(state),
                    vtk_image=pet_image)
            if self.pet_volume is not None:
                key = (state.pet_minimum, state.pet_maximum, state.pet_colormap, state.pet_opacity, state.pet_mode)
                if key != self._pet_property_key:
                    image = self.pet_volume.GetMapper().GetInput()
                    self.pet_volume.SetProperty(display_property(image, pet_property(state)))
                    self._pet_property_key = key
                self.pet_volume.SetVisibility(state.pet_visible and not state.volume_visible)
                mapper = self.pet_volume.GetMapper()
                mapper.SetSampleDistance(2. if interactive else CT_VOLUME_SAMPLE_DISTANCE[state.volume_quality])
                (mapper.SetBlendModeToComposite if state.pet_mode == 'composite' else mapper.SetBlendModeToMaximumIntensity)()
                mapper.RemoveAllClippingPlanes()
                if state.clip_enabled:
                    mapper.AddClippingPlane(self.clip_plane)
        self._sync_heatmap_volume(heatmap, fusion, state, interactive)
        opacities = dict(state.label_opacities)
        for value in (visible if not (heatmap and state.heatmap_mode == "volume") else ()):
            if self.surfaces[value] is None:
                label = self.labels[value]
                actor = surface_actor(self.data.mask_values == value, self.data.mask_affine,
                                      tuple(component / 255. for component in label.color),
                                      smoothing=state.surface_smoothing,
                                      decimation=state.surface_decimation,
                                      scalar_source=surface_heatmap)
                self.surfaces[value] = self.scene.add_actor(actor)
        heatmap_key = (None if heatmap is None else heatmap.source_id, state.heatmap_minimum,
                       state.heatmap_maximum, state.heatmap_colormap)
        if heatmap is not None:
            if heatmap_key != self._heatmap_display_key:
                table = heatmap_lookup_table(state.heatmap_colormap)
                table.SetTableRange(state.heatmap_minimum, state.heatmap_maximum)
                self.heatmap_legend.SetLookupTable(table)
                self.heatmap_legend.SetTitle(heatmap.units)
                self._heatmap_display_key = heatmap_key
            table = self.heatmap_legend.GetLookupTable()
            for actor in self.surfaces.values():
                if actor is not None:
                    mapper = actor.GetMapper(); mapper.SetLookupTable(table)
                    mapper.SetScalarRange(state.heatmap_minimum, state.heatmap_maximum)
                    mapper.UseLookupTableScalarRangeOn()
        self.heatmap_legend.SetVisibility(heatmap is not None and state.heatmap_legend)
        for value, actor in self.surfaces.items():
            if actor is not None:
                actor.SetVisibility(value in visible and not (heatmap is not None and state.heatmap_mode == 'volume'))
                actor.GetProperty().SetOpacity(state.surface_opacity * opacities.get(value, 1.))
                actor.GetMapper().RemoveAllClippingPlanes()
                if state.clip_enabled:
                    actor.GetMapper().AddClippingPlane(self.clip_plane)
        key = (state.cut_mode, state.cut_orientation, state.cut_index, state.cap_mode,
               state.visible_labels, state.window_center, state.window_width,
               state.cut_oblique, state.cut_tilt, state.cut_offset, interactive,
               state.fusion_id, state.pet_plane, state.pet_minimum, state.pet_maximum, state.pet_colormap, state.pet_opacity)
        if state.cut_visible and key != self._plane_key:
            self._build_plane(state)
            self._plane_key = key
        if self.plane is not None:
            self.plane.SetVisibility(state.cut_visible)
        if self.crop_widget is not None and not interactive:
            self.crop_widget.sync(state)
        self.renderer.ResetCameraClippingRange(); self.window.Render()

    def _sync_heatmap_volume(self, source, fusion, state, interactive):
        active = state.heatmap_volume_enabled
        if active:
            for actor in (self.volume, self.pet_volume,
                          self.fusion_volumes.actor if self.fusion_volumes is not None else None):
                if actor is not None:
                    actor.SetVisibility(False)
        if self.heatmap_volumes is not None:
            self.heatmap_volumes.sync(state, self.clip_plane, interactive)

    def set_plane(self, mode, orientation, index, visible=True):
        self.set_state(replace(self.state, cut_mode=mode,
            cut_dataset_id=self.data.image_dataset_id if mode == 'image' else None,
            cut_orientation=orientation, cut_index=index, cut_visible=visible))

    def _build_plane(self, state):
        from piriview.rendering.grayscale import render_grayscale_slice
        mode, orientation, index = state.cut_mode, state.cut_orientation, state.cut_index
        if self.plane is not None:
            self.renderer.RemoveActor(self.plane)
        if state.cut_oblique:
            self._build_oblique_plane(state)
            return
        if mode == "image":
            if self.data.image_values is None:
                raise ValueError("The image cut plane is unavailable")
            values, affine = self.data.image_values, self.data.image_affine
            center = self.data.window_center if state.window_center is None else state.window_center
            width = self.data.window_width if state.window_width is None else state.window_width
            source = plane_pixels(values, orientation, index)
            valid = np.isfinite(source)
            pixels = render_grayscale_slice(np.where(valid, source, center),
                                             window_center=center, window_width=width)
            from piriview.imaging.geometry import PlaneGeometry
            from piriview.three_d.oblique import ObliquePlane
            points = _plane_points(values.shape, affine, orientation, index)
            h, w = pixels.shape
            col, row = (points[1]-points[0])/w, (points[2]-points[0])/h
            geometry = PlaneGeometry(tuple(points[0]+(col+row)/2), tuple(row), tuple(col))
            pixels = self._blend_plane(pixels, ObliquePlane(tuple(points[0]), (0.,0.,1.), geometry, (h,w)), state)
            coverage = None if valid.all() else valid
            if state.cap_mode == 'segments':
                key = (orientation, index)
                if key != self._coverage_key:
                    self._sampled_labels = sampled_plane_labels(self.data.mask_values, self.data.mask_affine,
                        values.shape, affine, orientation, index)
                    self._coverage_key = key
                coverage = valid & np.isin(self._sampled_labels, state.visible_labels)
        else:
            values, affine = self.data.mask_values, self.data.mask_affine
            source = plane_pixels(values, orientation, index)
            pixels = np.zeros((*source.shape, 3), dtype=np.uint8)
            for value in state.visible_labels:
                pixels[source == value] = self.labels[value].color
            coverage = np.isin(source, state.visible_labels) if state.cap_mode == 'segments' else None
        self.plane = texture_plane(pixels, values.shape, affine, orientation, index, coverage)
        self.renderer.AddActor(self.plane)

    def _build_oblique_plane(self, state):
        from piriview.three_d.oblique import oblique_plane, sample_labels, sample_scalar
        from piriview.rendering.grayscale import render_grayscale_slice
        key = (state.cut_mode, state.cut_orientation, state.cut_index, state.cut_tilt, state.cut_offset, self.interactive)
        if key != self._oblique_key:
            image = state.cut_mode == 'image'
            values = self.data.image_values if image else self.data.mask_values
            affine = self.data.image_affine if image else self.data.mask_affine
            plane = oblique_plane(values.shape, affine, state, max_size=128 if self.interactive else 768)
            labels, label_coverage = sample_labels(self.data.mask_values, self.data.mask_affine, plane, with_coverage=True)
            scalar = sample_scalar(values, affine, plane) if image else None
            valid = np.isfinite(scalar) if image else label_coverage
            self._oblique_samples = (plane, labels, scalar, valid)
            self._oblique_key = key
        plane, labels, scalar, valid = self._oblique_samples
        if scalar is not None:
            center = self.data.window_center if state.window_center is None else state.window_center
            width = self.data.window_width if state.window_width is None else state.window_width
            pixels = render_grayscale_slice(np.where(valid, scalar, center), window_center=center, window_width=width)
            pixels = self._blend_plane(pixels, plane, state)
        else:
            pixels = np.zeros((*plane.shape, 3), dtype=np.uint8)
            for value in state.visible_labels:
                pixels[labels == value] = self.labels[value].color
        coverage = valid & np.isin(labels, state.visible_labels) if state.cap_mode == 'segments' else valid
        self.plane = physical_texture_plane(pixels, plane.corners, coverage)
        self.renderer.AddActor(self.plane)

    def _blend_plane(self, pixels, plane, state):
        fusion = self.data.fusion_for_state(state)
        if fusion is None or not state.pet_plane:
            return pixels
        from piriview.three_d.oblique import sample_scalar
        from piriview.three_d.fusion import blend_pet_plane
        key = (fusion.fusion_id, plane)
        if key != self._pet_plane_key:
            self._pet_plane_values = sample_scalar(fusion.pet.values, fusion.pet.affine, plane)
            self._pet_plane_key = key
        return blend_pet_plane(pixels, self._pet_plane_values, state)

    def fit(self, direction=(0., -1., .65)):
        self.scene.fit(direction); self.window.Render()

    def capture(self):
        return self.scene.capture()

    def close(self):
        if self.heatmap_volumes is not None:
            self.heatmap_volumes.close()
            self.heatmap_volumes = self._heatmap_grid = self._heatmap_grid_key = self._budget_key = None
        if self.crop_widget is not None:
            self.crop_widget.close()
        if self.fusion_volumes is not None:
            self.fusion_volumes.close()
        self.renderer.RemoveViewProp(self.heatmap_legend)
        self.scene.close()


def phantom_scene(window, phantom):
    scene = VtkScene(window)
    scene.add_volume(phantom.ct, phantom.ct_affine, volume_property((.85, .8, .7), -300., 900., .2))
    scene.add_volume(phantom.pet, phantom.pet_affine, volume_property((1., .15, .02), 0., 8., .8))
    surface = surface_actor(phantom.mask, phantom.ct_affine)
    surface.GetProperty().SetRepresentationToWireframe()
    scene.add_actor(surface)
    scene.add_actor(image_plane(phantom.ct[14], phantom.ct_affine, 14))
    scene.fit()
    return scene
