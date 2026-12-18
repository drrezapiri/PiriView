"""Reproducible local 3D performance profile; results are descriptive, not pass thresholds."""
from dataclasses import replace
import os
import statistics
import sys
import time

import numpy as np


def _resident_megabytes():
    if sys.platform == 'win32':
        import ctypes
        from ctypes import wintypes
        class Counters(ctypes.Structure):
            _fields_ = [('size', wintypes.DWORD), ('faults', wintypes.DWORD),
                        ('peak', ctypes.c_size_t), ('working', ctypes.c_size_t),
                        ('other', ctypes.c_size_t * 6)]
        counters = Counters()
        counters.size = ctypes.sizeof(counters)
        process = ctypes.windll.kernel32.GetCurrentProcess
        process.restype = wintypes.HANDLE
        if ctypes.windll.psapi.GetProcessMemoryInfo(wintypes.HANDLE(process()),
                                                     ctypes.byref(counters), counters.size):
            return round(counters.peak / 1024**2, 1)
        return None
    try:
        import resource
        value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return round(value / (1024 if sys.platform != 'darwin' else 1024 * 1024), 1)
    except (ImportError, OSError):
        return None


def performance_profile(output):
    import vtk
    from PIL import Image
    from piriview.three_d.backend_vtk import PatientScene
    from piriview.three_d.models import SceneData, SceneImage, SceneLabel, SceneState

    shape = (96, 112, 128)
    z, y, x = np.indices(shape)
    centre = np.array(shape)[:, None, None, None] / 2
    radius = ((z-centre[0]) / 34) ** 2 + ((y-centre[1]) / 42) ** 2 + ((x-centre[2]) / 48) ** 2
    mask = np.zeros(shape, dtype=np.uint8); mask[radius < 1] = 7
    image = np.clip(850 - 1300 * radius, -1000, 900).astype(np.float32)
    affine = np.diag((.8, .8, 1.5, 1.)); affine[:3, 3] = (-51.2, -44.8, -72.)
    state = SceneState('profile', (7,), 'image', 'ct', cut_index=48, cut_visible=False,
        clip_enabled=False, volume_visible=True, volume_quality='balanced',
        heatmap_source_id='image:ct', heatmap_minimum=-1000., heatmap_maximum=900.)
    source = SceneImage('ct', 'Synthetic CT', image, affine, 50., 1900., 'HU')
    data = SceneData(state, 'Synthetic performance profile', mask, affine,
        (SceneLabel(7, 'Ellipsoid', (40, 220, 70)),), image, affine, 'ct', 'Synthetic CT',
        50., 1900., (source,))
    window = vtk.vtkRenderWindow(); window.SetOffScreenRendering(1); window.SetSize(640, 480)
    report = {"status": "unavailable", "profile": "synthetic-96x112x128",
              "runtime": {"python": sys.version.split()[0], "platform": sys.platform,
                          "frozen": bool(getattr(sys, 'frozen', False)), "pid": os.getpid()},
              "vtk": vtk.vtkVersion.GetVTKVersion(), "voxel_count": int(np.prod(shape)),
              "surface_voxel_count": int(np.count_nonzero(mask))}
    if not window.SupportsOpenGL():
        report['reason'] = 'OpenGL context unavailable'
        return report
    start = time.perf_counter(); scene = PatientScene(window, data)
    try:
        report['cold_scene_seconds'] = round(time.perf_counter() - start, 4)
        scene.fit((0., -1., .5))
        frames = []
        for _ in range(12):
            begin = time.perf_counter(); scene.capture(); frames.append(time.perf_counter() - begin)
        updates = []
        for reduction in (.25, .5, .7):
            begin = time.perf_counter()
            scene.set_state(replace(scene.state, surface_decimation=reduction))
            updates.append(time.perf_counter() - begin)
        pixels = scene.capture(); Image.fromarray(pixels).save(output/'performance_profile.png')
        report.update(status='passed', frame_median_ms=round(statistics.median(frames)*1000, 2),
            frame_p95_ms=round(sorted(frames)[int(.95*(len(frames)-1))]*1000, 2),
            derived_surface_update_ms=[round(v*1000, 2) for v in updates],
            final_triangles=scene.surfaces[7].GetMapper().GetInput().GetNumberOfPolys(),
            peak_resident_mb=_resident_megabytes(), capabilities=window.ReportCapabilities()[:6000])
    finally:
        scene.close()
    return report
