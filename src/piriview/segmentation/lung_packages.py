"""Private ordered Lung calculation using authoritative shared morphology kernels."""
from dataclasses import dataclass, replace
from .perfusion_fraction import class_roles
from uuid import uuid4
import json
import numpy as np
from piriview.core.cancellation import cancellation_scope
from . import perfusion, postprocessing
from .effects import check_cancel, locked_at
from .models import LabelMap, SegmentLabel
from .packages import ProcessingPackage
from .processing_memory import Scratch, require_memory, progress_callback


@dataclass(frozen=True)
class PackageInput:
    source: object
    original: LabelMap
    package: ProcessingPackage
    planes: tuple
    locks: tuple
    name: str


def calculate(request, cancel, progress):
    source,item,package=request.source,request.original,request.package
    ProcessingPackage.from_record(package.record())
    count=item.values.size
    require_memory(perfusion.BATCH*512,'Package source sampling')
    with Scratch() as scratch, cancellation_scope(cancel.is_set):
        domain=scratch.array(item.values.shape,bool)
        protected=scratch.array(item.values.shape,bool)
        defect=scratch.array(item.values.shape,bool)
        progress(-1,'Validating anatomical lung coverage…')
        for start,xyz in perfusion.chunks(source):
            check_cancel(cancel)
            _,valid=perfusion.values_at_centres(source,xyz)
            end=start+len(xyz);old=item.values.reshape(-1)[start:end]
            if not np.isin(old,(0,1,2)).all():raise ValueError('Original perfusion segmentation contains unsupported label values')
            domain.reshape(-1)[start:end]=valid
            protected.reshape(-1)[start:end]=locked_at(xyz,request.locks)
            defect.reshape(-1)[start:end]=(old==1)&valid
        if not domain.any():raise ValueError('No eligible lung voxels')
        for number,(step,plane) in enumerate(zip(package.steps,request.planes),1):
            title=f'Step {number} of {len(package.steps)} — {postprocessing.OPERATIONS[step.operation]}'
            try:
                r=postprocessing.PostprocessRequest(item,1,step.operation,step.scope,plane,
                    step.radius_mm,step.size_limit,request.locks,cancel,0)
                spacing=postprocessing.validate_request(r)
                progress(-1,title)
                # Nested kernels report tile/phase progress with differing scales.
                # Keep them indeterminate; completed step/slice fractions are exact.
                token=progress_callback.set(lambda value,text:progress(-1,title+' · '+text))
                try:
                    selectors=[]
                    if step.scope=='volume':selectors=[((slice(None),)*3,tuple(spacing))]
                    else:
                        axes=(0,1,2) if step.scope=='all_planes' else (plane[0],)
                        for axis in axes:
                            indices=(plane[1],) if step.scope=='slice' else range(item.values.shape[axis])
                            for index in indices:
                                sel=[slice(None)]*3;sel[axis]=index
                                selectors.append((tuple(sel),tuple(spacing[a] for a in range(3) if a!=axis)))
                    for index,(sel,physical) in enumerate(selectors):
                        check_cancel(cancel)
                        after=postprocessing.process_binary(defect[sel],physical,step.operation,step.radius_mm,step.size_limit,cancel)
                        after &= domain[sel]
                        np.copyto(after,defect[sel],where=protected[sel])
                        defect[sel]=after
                        del after
                        progress((number-1+(index+1)/len(selectors))/len(package.steps),title)
                finally:progress_callback.reset(token)
            except Exception as error:
                check_cancel(cancel)
                raise ValueError(f'{title}: {error}') from error
        # Allocate only one final categorical output plus its immutable commit.
        require_memory(2*count+perfusion.BATCH*32,'Package result publication')
        output=np.empty(item.values.shape,np.uint8)
        for start in range(0,count,perfusion.BATCH):
            check_cancel(cancel);end=min(start+perfusion.BATCH,count)
            labels=np.where(domain.reshape(-1)[start:end],np.where(defect.reshape(-1)[start:end],1,2),0)
            locked=protected.reshape(-1)[start:end]
            if np.any(locked & (labels!=item.values.reshape(-1)[start:end])):
                raise ValueError('Protected regions conflict with the eligible defect/normal complement; no result created')
            output.reshape(-1)[start:end]=labels
        record=dict(kind='postprocess',fusion_id=source.fusion_id,background_id=source.background.dataset_id,
            overlay_id=source.overlay.dataset_id,anatomy_id=source.mask.segmentation_id,
            original_anatomy_id=source.background.masked_metadata['segmentation_id'],
            source_segmentation_id=item.segmentation_id,source_label_ids=[l.label_id for l in item.labels],
            package=package.record(),resolved_planes=request.planes)
        check_cancel(cancel)
        result=LabelMap('seg:'+uuid4().hex,'',request.name,output,item.affine,item.target_dataset_id,
            (SegmentLabel(1,'Perfusion defect',(220,60,70),origin='derived',created_by=source.creator),
             SegmentLabel(2,'Normal perfusion',(50,200,140),origin='derived',created_by=source.creator)),
            'PiriView Lung result: '+json.dumps(record,sort_keys=True),associations=item.image_associations,created_by=source.creator)
        record["class_roles"] = class_roles(result.labels)
        result = replace(result, association="PiriView Lung result: " + json.dumps(record, sort_keys=True))
        check_cancel(cancel)
        return result
