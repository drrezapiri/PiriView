"""Native-grid scalar textures for the detached renderer.

A missing sample has display code 0. In a partially covered source, [1, 2]
represents the finite source range. The image carries the mapping for every
actor that shares it, including after changes of preset or visibility.
"""
import numpy as np
import vtk
from vtk.util.numpy_support import numpy_to_vtk

from piriview.three_d.heatmap_budget import HeatmapBudget

_RANGE = 'PiriView finite source range'


def _code(values, low, high):
    if high == low:
        return np.ones_like(values, dtype=np.float64)
    # Avoid overflow of the span for opposite finite float64 extrema.
    if low < 0 < high and high > np.finfo(float).max + low:
        return 1 + (values * .5 - low * .5) / (high * .5 - low * .5)
    return 1 + (values - low) / (high - low)


def image_data(values, *, borrow=False, window=None, other_layer_bytes=0):
    values = np.asarray(values)
    if (values.ndim != 3 or 0 in values.shape or
            (values.dtype.kind not in 'iu' and not (values.dtype.kind == 'f' and values.itemsize in (4, 8)))):
        raise ValueError('3D display needs a nonempty real scalar grid')
    missing = False
    if values.dtype.kind == 'f':
        for plane in values:
            if not np.isfinite(plane).all():
                if np.isinf(plane).any():
                    raise ValueError('3D scalar volume contains infinity')
                missing = True

    image = vtk.vtkImageData()
    image.SetDimensions(*values.shape[::-1])
    if missing:
        if isinstance(window, vtk.vtkOpenGLRenderWindow) and not window.GetInitialized():
            window.Render()
        budget = HeatmapBudget.current(window, layer_bytes=other_layer_bytes)
        nbytes = values.size * np.dtype(np.float32).itemsize
        if (nbytes > min(budget.host_bytes, budget.texture_bytes)
                or max(values.shape) > budget.max_dimension):
            raise ValueError(f'Masked scalar layer {values.shape} needs {nbytes / 2**20:.1f} MiB '
                             'of display memory. Hide this layer to view the segmentation alone.')
        low, high = np.inf, -np.inf
        for plane in values:
            valid = np.isfinite(plane)
            low = min(low, float(np.min(plane, where=valid, initial=np.inf)))
            high = max(high, float(np.max(plane, where=valid, initial=-np.inf)))
        if low > high:
            low = high = 0.
        encoded = np.zeros(values.shape, dtype=np.float32)
        for dest, plane in zip(encoded, values):
            valid = np.isfinite(plane)
            dest[valid] = _code(plane[valid].astype(np.float64), low, high)
        source_range = vtk.vtkDoubleArray()
        source_range.SetName(_RANGE)
        source_range.SetNumberOfComponents(2)
        source_range.InsertNextTuple2(low, high)
        image.GetFieldData().AddArray(source_range)
        values, borrow = encoded, True
    native = np.ascontiguousarray(values, dtype=values.dtype.newbyteorder('='))
    # numpy_to_vtk keeps its own reference when borrowing a contiguous buffer.
    image.GetPointData().SetScalars(numpy_to_vtk(native.ravel(), deep=not borrow))
    return image


def masked_texture(image):
    return image.GetFieldData().HasArray(_RANGE)


def display_property(image, prop):
    """Map a fresh, source-unit property onto this image's actual texture."""
    bounds = image.GetFieldData().GetArray(_RANGE)
    if bounds is None:
        return prop
    low, high = bounds.GetTuple2(0)
    color, opacity = prop.GetRGBTransferFunction(), prop.GetScalarOpacity()
    mapped_color = vtk.vtkColorTransferFunction()
    mapped_alpha = vtk.vtkPiecewiseFunction()
    mapped_color.AddRGBPoint(0., *color.GetColor(low))
    mapped_alpha.AddPoint(0., 0.)
    mapped_alpha.AddPoint(.75, 0.)
    # Preserve endpoint clamping and the linear knots of our presets/windows.
    for func, count in ((color, 6), (opacity, 4)):
        values = {low, high}
        node = [0.] * count
        for index in range(func.GetSize()):
            func.GetNodeValue(index, node)
            if low < node[0] < high:
                values.add(node[0])
        for value in sorted(values):
            code = float(_code(value, low, high))
            if func is color:
                mapped_color.AddRGBPoint(code, *color.GetColor(value))
            else:
                mapped_alpha.AddPoint(code, opacity.GetValue(value))
    prop.SetColor(mapped_color)
    prop.SetScalarOpacity(mapped_alpha)
    prop.SetInterpolationTypeToNearest()
    return prop
