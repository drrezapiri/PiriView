"""Shared target adaptation for existing segmentation processors on a plane."""
from dataclasses import replace
import numpy as np
from piriview.segmentation.models import LabelMapPreview
from piriview.segmentation.service import sample_label_points
from piriview.segmentation.effects import EffectRequest,LockField,nearest_voxels
from piriview.segmentation.plane_editing import PlaneOperation


class PlaneEditingMixin:
    def plane_raster(self,target,item):
        """Transient worker input, never accepted as a stored LabelMap."""
        footprint=target.footprint
        points=footprint.points()
        labels=sample_label_points(item,points)
        affine=np.eye(4)
        normal=np.cross(footprint.row_step,footprint.column_step);normal/=np.linalg.norm(normal)
        affine[:3,:3]=np.column_stack((footprint.column_step,footprint.row_step,normal));affine[:3,3]=footprint.origin
        affine.flags.writeable=False
        raster=LabelMapPreview(**dict(vars(item),values=labels[None],affine=affine))
        native_locks=self._effect_locks(item)
        locks=[]
        inverse=np.linalg.inv(item.affine);xyz=points.reshape(-1,3)@inverse[:3,:3].T+inverse[:3,3]
        for field in native_locks:
            inside,nearest=nearest_voxels(xyz,field.mask_to_field,field.values.shape)
            values=(np.full(len(xyz),np.nan,dtype=field.values.dtype) if field.labels is None
                    else np.zeros(len(xyz),dtype=field.values.dtype))
            values[inside]=field.values[tuple(nearest[inside,::-1].T)]
            values=values.reshape((1,*target.shape));values.flags.writeable=False
            locks.append(LockField(values,np.eye(4),field.labels))
        return raster,tuple(locks),native_locks

    def prepare_plane_effect(self,target,threshold,*,kind,erase,point,connectivity,min_contacts,max_area_cm2):
        from .segmentation import EffectJob
        item,label=self.service.label();raster,locks,native_locks=self.plane_raster(target,item)
        seed=None
        if kind=='seeded':
            if point is None or len(point)!=2 or not np.isfinite(point).all():raise ValueError('Click a seed inside the physical plane')
            seed=tuple(int(x) for x in np.floor(np.array(point)+.5))
            if any(not 0<=p<n for p,n in zip(seed,target.shape)):raise ValueError('Click a seed inside the physical plane')
            world=target.source_plane.patient_point(*point);inverse=np.linalg.inv(item.affine)
            xyz=inverse[:3,:3]@world+inverse[:3,3]
            if not np.isfinite(target.pixels[seed]) or np.any(xyz<-.5) or np.any(xyz>=np.array(item.values.shape[::-1])-.5):
                raise ValueError('Click a finite seed inside the source and original mask')
        draft=self.service.reserve_effect(target,erase=erase,description='Orthogonal '+('Seeded 2D Grow' if kind=='seeded' else 'Current-plane Threshold'))
        pixels=target.pixels[None].view();pixels.flags.writeable=False
        processing=EffectRequest(raster,label.value,pixels,np.eye(4),locks,threshold,bool(erase),draft.cancel_event,
            self.service.HISTORY_BYTES,kind=kind,plane=(0,0),seed=seed,connectivity=connectivity,
            min_contacts=min_contacts,max_area_cm2=max_area_cm2)
        request=PlaneOperation(item,label.value,target.footprint,processing,'effect',np.isfinite(target.pixels),
            native_locks,draft.cancel_event,self.service.HISTORY_BYTES)
        return EffectJob(draft,self.service.revision,request)

    def prepare_plane_postprocess(self,target,operation,radius,size_limit):
        from .segmentation import EffectJob
        from piriview.segmentation.postprocessing import PostprocessRequest,validate_request,OPERATIONS
        from threading import Event
        item,label=self.service.label();raster,locks,native_locks=self.plane_raster(target,item)
        processing=PostprocessRequest(raster,label.value,operation,'slice',(0,0),radius,size_limit,locks,Event(),self.service.HISTORY_BYTES)
        validate_request(processing)
        draft=self.service.reserve_effect(target,erase=False,description='Orthogonal '+OPERATIONS[operation])
        processing=replace(processing,cancel_event=draft.cancel_event)
        request=PlaneOperation(item,label.value,target.footprint,processing,'postprocess',np.isfinite(target.pixels),
            native_locks,draft.cancel_event,self.service.HISTORY_BYTES)
        return EffectJob(draft,self.service.revision,request)
