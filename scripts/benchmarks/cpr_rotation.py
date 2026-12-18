"""Repeatable actual Qt presenter benchmark, including the input-to-pixmap boundary.

Run with QT_QPA_PLATFORM=offscreen OPENBLAS_NUM_THREADS=1 python
scripts/benchmarks/cpr_rotation.py --source-root /path/to/checkout --output result.json
Source root permits the *same harness* to exercise the accepted baseline.
Timings are instrumented wall milliseconds, not an on-screen photon measurement.
"""
import argparse
from collections import defaultdict
from dataclasses import replace
import json
import os
from pathlib import Path
import platform
import sys
import tempfile
import time

parser=argparse.ArgumentParser()
parser.add_argument('--source-root',type=Path,default=Path(__file__).resolve().parents[2])
parser.add_argument('--output',type=Path,required=True)
parser.add_argument('--slices',type=int,default=320)
parser.add_argument('--size',type=int,default=96)
parser.add_argument('--fov',type=float)
parser.add_argument('--profile',default='automatic')
parser.add_argument('--quick',action='store_true')
args=parser.parse_args()
sys.path.insert(0,str(args.source_root/'src'))
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import numpy as np
import nibabel as nib
import PySide6
from PySide6.QtCore import QEventLoop,QTimer
from PySide6.QtWidgets import QApplication
from piriview.ui.main_window import MainWindow
from piriview.app.importing import ImportChoice,ImportRole
from piriview.vascular.models import PathSource
from piriview.vascular.slab import SlabSettings
try:
    from piriview.core.cancellation import ComputationCancelled
except ImportError:  # Accepted VASC-12 predates cooperative CPR cancellation.
    class ComputationCancelled(Exception):
        pass
from piriview.ui.vascular.presenter import VascularPresenter
import piriview.vascular.reconstruction as reconstruction
import piriview.imaging.resampling as sampling
import piriview.ui.vascular.cpr_presenter as presentation

stages=defaultdict(list)
def instrument(module,name,label):
    original=getattr(module,name)
    def call(*a,**kw):
        start=time.perf_counter()
        try:return original(*a,**kw)
        finally:stages[label].append(1000*(time.perf_counter()-start))
    setattr(module,name,call)
instrument(reconstruction,'parameterize_path','geometry')
instrument(reconstruction,'composite_slab','surface_and_sampling')
for name in ('straightened_reslice','stretched_reslice','projected_reslice','orthogonal_reslice'):
    instrument(reconstruction,name,'surface_and_sampling')
instrument(sampling,'_sample_points_tile','trilinear_tile')
instrument(sampling,'sample_points','physical_sampling')
import piriview.vascular.cpr as physical_cpr
physical_cpr.sample_points=sampling.sample_points
instrument(presentation,'render_grayscale_slice','window_grayscale')
instrument(presentation.CprPresenter,'emit','derived_notification')
app=QApplication.instance() or QApplication([])
window=MainWindow();window.resize(1200,800);window.show();app.processEvents()
def pause(ms):
    loop=QEventLoop();QTimer.singleShot(ms,loop.quit);loop.exec()

def pump(predicate,seconds=60):
    until=time.perf_counter()+seconds
    while not predicate() and time.perf_counter()<until:
        pause(2)
    if not predicate():raise RuntimeError('Benchmark reconstruction timed out: '+cpr.status.text()+' '+str(cpr.failed))
def stats(values):
    return {'n':len(values),'median_ms':round(float(np.median(values)),3),'p95_ms':round(float(np.percentile(values,95)),3)} if values else {'n':0}
report={'environment':{'platform':platform.platform(),'python':platform.python_version(),'numpy':np.__version__,
    'qt':PySide6.__version__,'cpu':next((line.split(':',1)[1].strip() for line in Path('/proc/cpuinfo').read_text().splitlines() if line.startswith('model name')),platform.processor()) if Path('/proc/cpuinfo').exists() else platform.processor(),'logical_cpus':os.cpu_count(),
    'openblas_threads':os.environ.get('OPENBLAS_NUM_THREADS','unset'),'source_root':str(args.source_root),'profile':args.profile,'slices':args.slices,'size':args.size,'fov_mm':args.fov},'scenarios':[]}
with tempfile.TemporaryDirectory() as temporary:
    z,y,x=(axis.astype(np.float32) for axis in np.ogrid[:args.slices,:args.size,:args.size])
    volume=40+z*.3+y*.7+x+80*np.sin(x/9)+25*np.cos(z/30)
    image=nib.Nifti1Image(volume.transpose(2,1,0),np.diag([.7,.7,.8,1.]));image.header.set_xyzt_units('mm')
    file=Path(temporary)/'synthetic.nii';nib.save(image,file)
    scan=window.controller.scan_import([file]);prepared=window.controller.prepare_import(scan,tuple(ImportChoice(c.key,ImportRole.IMAGE,reviewed=True) for c in scan.candidates),replace_workspace=False)
    window.controller.commit_import(prepared);data=window.imaging.loaded_dataset(prepared.descriptors[0].dataset_id)
    for cell in range(4):window.controller.assign_series_to_cell(data.dataset_id,cell_id=cell)
    combo=window.viewer_toolbar.workspace_selector
    combo.setCurrentIndex(combo.findData('vascular'));app.processEvents()
    ui=window.workspace_manager.context_area.currentWidget().findChild(VascularPresenter);cpr=ui.cpr
    g=data.mpr_geometry
    ui.service.new(PathSource.from_dataset(data))
    for index in np.linspace(12,args.slices-20,12):
        ui.service.add(g.patient_point(index,args.size/2+9*np.sin(index/80),args.size/2+7*np.cos(index/65)))
    ui.service.finish(window.controller.current_user);ui.service.smooth();window.controller.notify_vascular_changed()
    if hasattr(window.controller.user_preferences(),'rendering_performance'):
        window.controller.set_user_preferences(replace(window.controller.user_preferences(),rendering_performance=args.profile))
    inputs={};armed={};scheduled={};queued={};queue_wait=[];frames=[];computed=[];submitted=[];cancelled=[]
    original_arm=cpr.timer.start
    def arm(*a):
        now=time.perf_counter()
        for r in cpr.requests.values():armed.setdefault(r.key,now)
        return original_arm(*a)
    cpr.timer.start=arm
    original_submit=cpr.submit
    def submit():
        now=time.perf_counter()
        for request in cpr.requests.values():
            if request.key in inputs and request.key not in scheduled:scheduled[request.key]=now
        return original_submit()
    cpr.timer.timeout.disconnect();cpr.timer.timeout.connect(submit)
    original_worker_submit=cpr.worker.submit
    def worker_submit(requests):
        now=time.perf_counter()
        for r in requests:queued.setdefault((r.key,getattr(r,'display_stride',1)),now)
        return original_worker_submit(requests)
    cpr.worker.submit=worker_submit
    original_compute=cpr.worker.compute
    def compute(requests):
        begin=time.perf_counter()
        submitted.extend(r.key for r in requests)
        for r in requests:queue_wait.append(1000*(begin-queued.pop((r.key,getattr(r,'display_stride',1)),begin)))
        try:result=original_compute(requests)
        except ComputationCancelled:
            cancelled.extend(r.key for r in requests)
            raise
        stages['compute_batch'].append(1000*(time.perf_counter()-begin))
        computed.extend(r.key for r,result,error in result)
        return result
    cpr.worker.compute=compute
    for viewport in window.viewports:
        original=viewport.set_grayscale_image
        def presented(*a,_original=original,_cell=viewport.cell_id,**kw):
            begin=time.perf_counter();result=_original(*a,**kw)
            cached=cpr.results.get(_cell)
            if cached and cached[0] in inputs:
                frames.append((cached[0],time.perf_counter(),getattr(cached[1],'preview',False)))
            stages['qt_pixmap'].append(1000*(time.perf_counter()-begin))
            return result
        viewport.set_grayscale_image=presented
    def ready():
        return all(cpr.results.get(cell,(None,))[0]==r.key and not getattr(cpr.results[cell][1],'preview',False)
                   for cell,r in cpr.requests.items() if window.navigation.is_cell_visible(cell))
    modes=('straightened','stretched','projected')
    cases=[(m,'thin',1) for m in modes]+[('straightened',slab,1) for slab in ('mip','minip','average')]+[('straightened','thin',3)]
    if args.quick:cases=[cases[0]]
    for mode,slab,cells in cases:
        for old in tuple(ui.service.annotations.views):ui.service.remove_view(old.cell_id)
        window.controller.notify_vascular_changed()
        stages.clear()
        for cell in range(cells):
            window.controller.select_cell(cell);cpr.show(mode)
            if slab!='thin':cpr.change(cell,slab=SlabSettings(slab,4.))
            if args.fov is not None:cpr.change(cell,fov_mm=args.fov)
        start=time.perf_counter()
        for r in cpr.requests.values():inputs[r.key]=start
        pump(ready);initial=1000*(time.perf_counter()-start)
        initial_stages={name:stats(values) for name,values in stages.items()}
        for sequence in ('discrete','wheel','scrollbar'):
            print('RUN',mode,slab,cells,sequence,flush=True)
            frames.clear();computed.clear();submitted.clear();cancelled.clear();stages.clear();inputs.clear();armed.clear();scheduled.clear();queued.clear();queue_wait.clear()
            for i in range(12 if sequence=='discrete' else 30):
                window.controller.select_cell(0)
                if sequence=='wheel':
                    from PySide6.QtCore import QPoint,QPointF,Qt
                    from PySide6.QtGui import QWheelEvent
                    event=QWheelEvent(QPointF(50,50),QPointF(50,50),QPoint(),QPoint(0,120),Qt.MouseButton.NoButton,Qt.KeyboardModifier.NoModifier,Qt.ScrollPhase.NoScrollPhase,False)
                    begin=time.perf_counter();app.sendEvent(window.viewports[0],event)
                elif sequence=='scrollbar':
                    if i==0:cpr.adapters[0].begin_navigation()
                    begin=time.perf_counter();cpr.adapters[0].set_navigation_value((i+1)*137)
                else:
                    begin=time.perf_counter();cpr.set_angle(float(i*3+2))
                for r in cpr.requests.values():inputs.setdefault(r.key,begin)
                if sequence=='discrete':pump(ready)
                else:pause(12)
            if sequence=='scrollbar':cpr.adapters[0].end_navigation()
            stop=time.perf_counter();pump(ready)
            first_frames={}
            for key,when,preview in frames:first_frames.setdefault(key,when)
            latencies=[1000*(when-inputs[key]) for key,when in first_frames.items() if key in inputs]
            final_latencies=[1000*(when-inputs[key]) for key,when,preview in frames if not preview and key in inputs]
            seen={key for key,_,_ in frames}
            report['scenarios'].append({'mode':mode,'slab':slab,'cells':cells,'sequence':sequence,'initial_ms':round(initial,3),'initial_stages':initial_stages,
                'latency':stats(latencies),'final_latency':stats(final_latencies),'displayed_frames':len(frames),'settle_to_final_ms':round(1000*(time.perf_counter()-stop),3),
                'inputs':len(inputs),'submitted':len(submitted),'computed':len(computed),'cancelled':len(cancelled),'not_submitted':len(set(inputs)-set(submitted)),'computed_not_displayed':len([k for k in computed if k not in seen]),
                'preview_to_final':stats([1000*(when-max(t for k,t,p in frames if p and k==key and t<=when)) for key,when,preview in frames if not preview and any(p and k==key and t<=when for k,t,p in frames)]),
                'preview_frames':sum(p for _,_,p in frames),'input_to_schedule':stats([1000*(scheduled[k]-t) for k,t in inputs.items() if k in scheduled]),
                'input_to_timer':stats([1000*(armed[k]-t) for k,t in inputs.items() if k in armed]),
                'debounce':stats([1000*(scheduled[k]-armed[k]) for k in scheduled if k in armed]),
                'surface_construction_and_validation_total_ms':round(max(0,sum(stages['surface_and_sampling'])-sum(stages['physical_sampling'])),3),
                'schedule_to_worker':stats(queue_wait),
                'stages':{name:stats(values) for name,values in stages.items()}})
    ui.service.restore();window.controller.notify_vascular_changed()
window.close();app.processEvents()
try:
    import resource
    report['peak_process_rss_mib']=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024
except ImportError:pass
args.output.write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(report,indent=2))
