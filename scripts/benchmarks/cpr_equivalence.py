"""Capture identical anisotropic/oblique fixtures on any checkout for comparison.

Run twice with --source-root BASELINE and CURRENT, then compare every NPZ array
with numpy.testing.assert_array_equal (including NaNs). No GUI or display preview.
"""
import argparse
from dataclasses import replace
from pathlib import Path
import sys
import numpy as np

parser=argparse.ArgumentParser()
parser.add_argument('--source-root',type=Path,required=True)
parser.add_argument('--output',type=Path,required=True)
args=parser.parse_args()
sys.path[:0]=[str(args.source_root/'src'),str(args.source_root/'tests')]
from test_vascular_cpr import analytical
from piriview.vascular.reconstruction import Reconstructor,ReconstructionRequest
from piriview.vascular.views import VesselView
from piriview.vascular.slab import SlabSettings

data,path=analytical.__wrapped__()
arrays={}
for smooth in (False,True):
    path=replace(path,smooth=smooth)
    engine=Reconstructor()
    for kind in ('straightened','stretched','projected','orthogonal'):
        for slab in (('thin','mip','minip','average') if kind in ('straightened','stretched') else ('thin',)):
            view=VesselView(0,kind,path.path_id,path.source.image_id,rotation_deg=31.,fov_mm=8.,slab=SlabSettings(slab,3.))
            result=engine.calculate(ReconstructionRequest(path.case_id,view,path,data))
            prefix=f'{smooth}_{kind}_{slab}'
            for field in ('values','points_lps','row_mm','column_mm'):
                arrays[f'{prefix}_{field}']=getattr(result.reslice,field)
            arrays[f'{prefix}_spacing']=result.spacing
            if result.reslice.mapping is not None and result.reslice.mapping.mode=='projected':
                for field in ('arc_map','depth','ambiguous','owner_low','owner_high'):
                    arrays[f'{prefix}_{field}']=getattr(result.reslice.mapping,field)
np.savez_compressed(args.output,**arrays)
print(f'{len(arrays)} numerical arrays captured')
