"""Compare complete result/Undo lifetimes in isolated CPython processes.

Use --source-root with a detached baseline checkout. No resource guards bypassed.
"""
import argparse
import gc
import hashlib
import json
from pathlib import Path
import sys
import time
from threading import Event
from types import SimpleNamespace
import numpy as np
from benchmark_postprocess import lungs, peak_rss


def digest(values):
    h = hashlib.sha256()
    flat = values.reshape(-1)
    for start in range(0, values.size, 65536):
        h.update(memoryview(flat[start:start+65536]).cast('B'))
    return h.hexdigest()


def main():
    p = argparse.ArgumentParser(__doc__)
    p.add_argument('--source-root', default=str(Path(__file__).resolve().parents[1]))
    p.add_argument('--shape', default='192,512,512')
    p.add_argument('--dtype', default='int64')
    p.add_argument('--operation', default='erode')
    args = p.parse_args()
    # benchmark_postprocess imports the active checkout; reload below from the
    # explicitly requested tree before importing the lifecycle under comparison.
    for name in list(sys.modules):
        if name == 'piriview' or name.startswith('piriview.'):
            del sys.modules[name]
    sys.path.insert(0, str(Path(args.source_root)/'src'))
    from piriview.segmentation.models import LabelMap, SegmentLabel
    from piriview.segmentation.postprocessing import PostprocessRequest, calculate_postprocess
    from piriview.segmentation.service import SegmentationService
    from piriview.imaging.geometry import PlaneGeometry
    from piriview.core.snapshots import immutable_backing
    shape = tuple(map(int, args.shape.split(',')))
    item = LabelMap('seg:benchmark', '', 'Lungs', lungs(shape).astype(args.dtype),
                    np.diag([.7,.7,1.5,1.]), 'source',
                    (SegmentLabel(1,'Lungs',(20,200,80)),), 'native')
    service = SegmentationService()
    service.commit((item,), replace_workspace=True)
    service.select((item.segmentation_id, 1))
    target = SimpleNamespace(source_plane=PlaneGeometry((0,0,0),(.7,0,0),(0,.7,0)))
    draft = service.reserve_effect(target, erase=False, description='Postprocess benchmark')
    revision = service.revision
    request = PostprocessRequest(item,1,args.operation,'volume',(0,0),1.,0.,(),draft.cancel_event,256*1024**2)
    source_hash = digest(item.values)
    stages = {'input': round(peak_rss()/1024**2,1)}
    times = {}
    start = time.perf_counter()
    result = calculate_postprocess(request)
    times['prepare'] = round(time.perf_counter()-start,3)
    stages['prepare'] = round(peak_rss()/1024**2,1)
    values_hash, indices_hash = digest(result.values), digest(result.indices)
    changed = len(result.indices)
    output_storage = immutable_backing(result.values)
    start = time.perf_counter()
    service.accept_effect(draft, revision, result)
    service.finish_stroke()
    times['commit'] = round(time.perf_counter()-start,4)
    stages['commit'] = round(peak_rss()/1024**2,1)
    assert immutable_backing(service.get(item.segmentation_id).values) is output_storage
    del output_storage, result, draft, request
    gc.collect()
    for redo, name in ((False,'undo'),(True,'redo')):
        start = time.perf_counter()
        service.history(redo)
        times[name] = round(time.perf_counter()-start,3)
        stages[name] = round(peak_rss()/1024**2,1)
        assert digest(service.get(item.segmentation_id).values) == (values_hash if redo else source_hash)
    assert digest(item.values) == source_hash
    print(json.dumps(dict(operation=args.operation,dtype=args.dtype,shape=shape,changed=changed,
                          result_sha256=values_hash,indices_sha256=indices_hash,
                          peak_rss_mib=stages,seconds=times)))


if __name__ == '__main__':
    main()
