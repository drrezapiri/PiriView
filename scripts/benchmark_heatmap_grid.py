"""Measure one synthetic CPU preparation in a fresh process. Shape is Z Y X."""
import argparse
import json
import time
from types import SimpleNamespace

import numpy as np

from piriview.three_d.heatmap_volume import build_heatmap_grid
from piriview.three_d.performance import _resident_megabytes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('shape', nargs=3, type=int)
    parser.add_argument('geometry', choices=('compact', 'lungs', 'vessel', 'islands', 'branches'))
    parser.add_argument('--resolution', choices=('automatic', 'original', 'balanced', 'low'))
    parser.add_argument('--render', action='store_true', help='Also measure the isolated VTK scene at 256 × 256 pixels')
    parser.add_argument('--cancel-probe', action='store_true', help='Measure cooperative cancellation after sampling begins')
    args = parser.parse_args()
    depth, height, width = args.shape
    mask = np.zeros(args.shape, np.uint8)
    y, x = np.ogrid[:height, :width]
    for z, plane in enumerate(mask):
        t = z / (depth - 1)
        if args.geometry == 'compact':
            plane[(x/width-.5)**2 + (y/height-.5)**2 + (t-.5)**2 < .46**2] = 1
        elif args.geometry == 'lungs':
            plane[((abs(x/width-.5)-.23)/.22)**2 + ((y/height-.5)/.44)**2 + ((t-.5)/.49)**2 < 1] = 1
        elif args.geometry == 'islands':
            if z in (0, depth-1):
                plane[0, 0] = plane[-1, -1] = 1
        else:
            i, j = round(t*(height-1)), round(t*(width-1))
            plane[i, j] = 1
            if args.geometry == 'branches':
                plane[i, width-1-j] = plane[height-1-i, j] = 1
    source = np.broadcast_to(np.arange(width, dtype=np.float32)-width/2, mask.shape)
    affine = np.diag((.75, .85, 1.5, 1.))
    record = dict(shape=args.shape, geometry=args.geometry, selected=int(mask.sum()))
    bounds = [np.flatnonzero(mask.any(axis=tuple(j for j in range(3) if i != j))) for i in range(3)]
    record['padded_voxels'] = int(np.prod([b[-1]-b[0]+3 for b in bounds]))
    start = time.perf_counter()
    try:
        grid = build_heatmap_grid(mask, affine, (1,), SimpleNamespace(values=source, affine=affine),
                                  **({'resolution': args.resolution} if args.resolution else {}))
        record.update(effective=grid.values.shape, valid=grid.sample_count)
    except ValueError as error:
        record['refused'] = str(error)
    record.update(seconds=round(time.perf_counter()-start,3), peak_MiB=_resident_megabytes())
    if args.render and 'effective' in record:
        import gc
        import vtk
        import weakref
        from dataclasses import replace
        from piriview.three_d.backend_vtk import PatientScene
        from piriview.three_d.models import SceneData, SceneImage, SceneLabel, SceneState
        del grid
        window = vtk.vtkRenderWindow()
        window.SetOffScreenRendering(True)
        window.SetSize(256,256)
        image = SceneImage('a','Ramp',source,affine)
        settings = dict(heatmap_resolution=args.resolution) if args.resolution else {}
        state = SceneState('s',(1,),heatmap_source_id='image:a',heatmap_mode='volume',
                           heatmap_minimum=-width/2,heatmap_maximum=width/2,**settings)
        data = SceneData(state,'Synthetic',mask,affine,(SceneLabel(1,'Structure',(0,255,0)),),
                         available_images=(image,replace(image,dataset_id='b')))
        start = time.perf_counter()
        scene = PatientScene(window,data)
        window.WaitForCompletion()
        record['first_frame_s'] = round(time.perf_counter()-start,3)
        timings = []
        for _ in range(5):
            start = time.perf_counter()
            scene.renderer.GetActiveCamera().Azimuth(3)
            window.Render()
            window.WaitForCompletion()
            timings.append(time.perf_counter()-start)
        record['median_rotation_ms'] = round(float(np.median(timings))*1000,1)
        start = time.perf_counter()
        scene.set_state(replace(state,heatmap_source_id='image:b'))
        window.WaitForCompletion()
        record['switch_s'] = round(time.perf_counter()-start,3)
        record['render_peak_MiB'] = _resident_megabytes()
        record['vtk'] = vtk.vtkVersion.GetVTKVersion()
        record['renderer'] = next((l for l in window.ReportCapabilities().splitlines()
                                    if 'OpenGL renderer string' in l),window.GetClassName())
        grid_ref = weakref.ref(scene._heatmap_grid)
        scene.close()
        del scene
        gc.collect()
        record['released_grid'] = grid_ref() is None
    if args.cancel_probe:
        from threading import Event
        cancel = Event()
        request_time = []
        def interrupt(phase, completed, total):
            if phase == 'Sampling selected voxels' and not cancel.is_set():
                request_time.append(time.perf_counter())
                cancel.set()
        try:
            build_heatmap_grid(mask, affine, (1,), SimpleNamespace(values=source,affine=affine),
                               cancel=cancel, progress=interrupt)
        except ValueError as error:
            if not request_time or 'cancelled' not in str(error):
                raise
            record['cancel_ms'] = round((time.perf_counter()-request_time[0])*1000,2)
    print(json.dumps(record))


if __name__ == '__main__':
    main()
