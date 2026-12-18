"""Conservative peak budgets for the detached renderer's derived scalar grid."""
from dataclasses import dataclass
from math import prod
import sys

from piriview.segmentation.processing_memory import available_memory, MiB


@dataclass(frozen=True)
class HeatmapBudget:
    host_bytes: int
    texture_bytes: int
    max_dimension: int

    @classmethod
    def current(cls, window=None, *, layer_bytes=0, old_grid_bytes=0):
        # Free host memory already excludes resident inputs. Reserve room for
        # VTK staging, meshes, the old mapper during replacement and driver use.
        host = available_memory() // 2 - 32 * MiB - layer_bytes
        texture = 384 * MiB
        dimension = 2048
        if window is not None and getattr(window, 'GetInitialized', lambda: False)():
            import vtk
            window.MakeCurrent()
            if window.IsCurrent():
                measured = vtk.vtkTextureObject.GetMaximumTextureSize3D(window)
                if measured > 0:
                    dimension = measured
                extensions = (window.ReportCapabilities() or '').split()
                if 'GL_NVX_gpu_memory_info' in extensions:
                    # NVX CURRENT_AVAILABLE_VIDMEM in KiB, for this exact context.
                    free = [0]
                    window.GetState().vtkglGetIntegerv(0x9049, free)
                    if free[0] > 0:
                        texture = free[0] * 1024 // 2
                elif sys.platform == 'win32':
                    devices = vtk.vtkGPUInfoList()
                    devices.Probe()
                    if devices.GetNumberOfGPUs() == 1:
                        dedicated = devices.GetGPUInfo(0).GetDedicatedVideoMemory()
                        if dedicated > 0:
                            texture = dedicated // 3
        return cls(host, texture - layer_bytes - old_grid_bytes, dimension)

    def grid(self, extent, resolution):
        if resolution not in ('automatic', 'original', 'balanced', 'low'):
            raise ValueError('Unknown heatmap resolution')
        factor = {'balanced': 2, 'low': 4}.get(resolution, 1)
        def dimensions(factor):
            return tuple((int(n) + factor - 1) // factor + 2 for n in extent)

        def fits(shape):
            voxels = prod(shape)
            return (12 * voxels <= self.host_bytes and 8 * voxels <= self.texture_bytes
                    and max(shape) <= self.max_dimension)

        shape = dimensions(factor)
        if fits(shape):
            return factor, shape
        # The largest factor represents one occupied texel plus transparent padding.
        upper = max(factor, max(int(n) for n in extent))
        if resolution == 'original' or not fits(dimensions(upper)):
            voxels = prod(shape)
            raise ValueError(f'Heatmap display limit for {shape} (Z,Y,X): needs '
                             f'{12*voxels/MiB:.1f} MiB host and {8*voxels/MiB:.1f} MiB texture '
                             f'allowance; available {max(0,self.host_bytes)/MiB:.1f} and '
                             f'{max(0,self.texture_bytes)/MiB:.1f} MiB, max axis {self.max_dimension}.')
        lower = factor + 1
        while lower < upper:
            mid = (lower + upper) // 2
            if fits(dimensions(mid)):
                upper = mid
            else:
                lower = mid+1
        return lower, dimensions(lower)
