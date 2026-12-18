"""POSTPROCESS-01 isolated-process timing/RSS benchmark (Linux or Windows).

python scripts/benchmark_postprocess.py [--reference] --operation close
Reference removes only the former fixed-cap rejection, retaining its kernel.
"""
import argparse
import json
import sys
import time
from threading import Event
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from piriview.segmentation.postprocessing import process_binary, _process_binary_reference


def peak_rss():
    if sys.platform == "win32":
        import ctypes
        class Counters(ctypes.Structure):
            _fields_=[("cb",ctypes.c_ulong),("faults",ctypes.c_ulong)]+[(n,ctypes.c_size_t) for n in
              ("peak","working","peak_paged","paged","peak_nonpaged","nonpaged","pagefile","peak_pagefile")]
        info=Counters();info.cb=ctypes.sizeof(info)
        ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.windll.kernel32.GetCurrentProcess(),ctypes.byref(info),info.cb)
        return info.peak
    import resource
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*(1 if sys.platform=="darwin" else 1024)


def lungs(shape):
    mask=np.empty(shape,bool)
    y,x=np.ogrid[:shape[1],:shape[2]]
    transverse=((y-(shape[1]-1)/2)/(shape[1]*.47))**2+np.minimum(
        ((x-shape[2]*.25)/(shape[2]*.23))**2,((x-shape[2]*.75)/(shape[2]*.23))**2)
    for z in range(shape[0]):
        mask[z]=((z-(shape[0]-1)/2)/(shape[0]*.47))**2+transverse<1
    # Enclosed cavities, narrow defects and small independent islands.
    mask[40:150,250:253,120:123]=False
    mask[80:83,160:163,380:383]=False
    mask[20:23,25:28,25:28]=True
    return mask


def main():
    parser=argparse.ArgumentParser(__doc__)
    parser.add_argument("--operation",required=True)
    parser.add_argument("--reference",action="store_true")
    parser.add_argument("--shape",default="192,512,512")
    parser.add_argument("--transaction",action="store_true")
    args=parser.parse_args()
    mask=lungs(tuple(int(n) for n in args.shape.split(",")))
    if args.transaction:
        from piriview.segmentation.models import LabelMap, SegmentLabel
        from piriview.segmentation.postprocessing import PostprocessRequest, calculate_postprocess
        item=LabelMap("seg:benchmark", "", "Lungs", mask.astype(np.int64),
                      np.diag([.7,.7,1.5,1.]), "source",
                      (SegmentLabel(1,"Lungs",(20,200,80)),), "native")
        request=PostprocessRequest(item,1,args.operation,"volume",(0,0),1.,0.,(),Event(),256*1024**2)
    baseline=peak_rss();start=time.perf_counter()
    changed=None
    if args.transaction:
        transaction=calculate_postprocess(request)
        changed=len(transaction.indices)
        result=transaction.values==1
    else:
        result=(_process_binary_reference if args.reference else process_binary)(mask,(1.5,.7,.7),args.operation,
                       1.,2 if args.operation=="keep_largest_n" else 0 if args.operation=="fill_holes" else 50.,Event())
    elapsed=time.perf_counter()-start
    import hashlib
    print(json.dumps(dict(operation=args.operation,reference=args.reference,transaction=args.transaction,changed_voxels=changed,shape=list(mask.shape),
        spacing=[1.5,.7,.7],radius_mm=1.,seconds=round(elapsed,3),peak_rss_mib=round(peak_rss()/1024**2,1),
        input_rss_mib=round(baseline/1024**2,1),foreground=int(result.sum()),sha256=hashlib.sha256(result.tobytes()).hexdigest())))


if __name__=="__main__":main()
