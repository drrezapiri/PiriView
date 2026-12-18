"""Capture approved Fusion numerical relationships for existing segment tools."""
import numpy as np
from piriview.segmentation.intensity import FusionRanges, IntensityField, eligible_fields
from piriview.imaging.models import LoadedImageDataset
from piriview.imaging.pet import scalar_value_units


class FusionIntensityMixin:
    def fusion_for_cell(self,cell_id):
        if cell_id is None or cell_id in self.derived_views:return None
        identity=(self.navigation.context(cell_id) or {}).get("dataset_id","")
        return self.imaging.fusion_descriptor(identity)

    def fusion_intensity_sources(self,cell_id):
        fusion=self.fusion_for_cell(cell_id)
        if fusion is None:return None
        rows=[]
        for role,identity in (("Background",fusion.base_dataset_id),("Overlay",fusion.overlay_dataset_id)):
            dataset=self.imaging.loaded_dataset(identity)
            name=getattr(dataset,"description","") or getattr(dataset,"modality","") or identity
            modality=getattr(dataset,"modality","").strip()
            if modality and name!=modality:name=f"{modality} · {name}"
            units=scalar_value_units(dataset) if isinstance(dataset,LoadedImageDataset) else "Unavailable source"
            rows.append((role,name,units,identity))
        return fusion.dataset_id,tuple(rows)

    def fusion_intensity_stamp(self,cell_id):
        fusion=self.fusion_for_cell(cell_id)
        if fusion is None:return ()
        return (fusion.dataset_id,tuple((identity,id(getattr(self.imaging.loaded_dataset(identity),"volume",None)))
                   for identity in (fusion.base_dataset_id,fusion.overlay_dataset_id)))

    def validate_intensity(self,cell_id,threshold):
        if not isinstance(threshold,FusionRanges):return self._validate_threshold(threshold)
        fusion=self.fusion_for_cell(cell_id)
        if fusion is None or threshold.fusion_id!=fusion.dataset_id:
            raise ValueError("Fusion intensity target changed; select its ranges again")
        if threshold.background is None and threshold.overlay is None:
            raise ValueError("Enable at least one Fusion intensity constraint")
        return FusionRanges(fusion.dataset_id,self._validate_threshold(threshold.background),
                            self._validate_threshold(threshold.overlay))

    def intensity_fields(self,cell_id,item,threshold):
        threshold=self.validate_intensity(cell_id,threshold)
        fusion=self.fusion_for_cell(cell_id)
        if fusion is None:return ()
        ranges=threshold if isinstance(threshold,FusionRanges) else FusionRanges(fusion.dataset_id,threshold)
        if ranges.background is None and ranges.overlay is None:
            raise ValueError("Enable at least one Fusion intensity constraint")
        # Start with the existing segmentation->background mapping, then compose
        # the exact approved Fusion pair. No inferred transitive registration.
        mapping=self.service.mapping(item,fusion.base_dataset_id,self.imaging.image_coordinate_mapping)
        if mapping.transform is None:raise ValueError("Fusion segmentation alignment requires review")
        first=np.eye(4);first[:3,:3]=np.asarray(mapping.transform.rotation).reshape(3,3)
        first[:3,3]=mapping.transform.translation
        result=[]
        for identity,bounds in ((fusion.base_dataset_id,ranges.background),(fusion.overlay_dataset_id,ranges.overlay)):
            if bounds is None:continue
            dataset=self.imaging.loaded_dataset(identity)
            if not isinstance(dataset,LoadedImageDataset) or dataset.mpr_geometry is None:
                raise ValueError("Enabled Fusion intensity source is unavailable")
            transform=first
            if identity!=fusion.base_dataset_id:
                mapping=self.imaging.image_coordinate_mapping(fusion.base_dataset_id,identity)
                if mapping.transform is None:raise ValueError("Fusion overlay alignment requires review")
                pair=np.eye(4);pair[:3,:3]=np.asarray(mapping.transform.rotation).reshape(3,3)
                pair[:3,3]=mapping.transform.translation
                transform=pair@first
            result.append(IntensityField(identity,dataset.volume,dataset.mpr_geometry,
                                         transform@item.affine,bounds))
        return tuple(result)

    def fusion_qualifier(self,target,threshold):
        item,_=self.service.label()
        fields=self.intensity_fields(target.cell_id,item,threshold)
        inverse=np.linalg.inv(item.affine)
        locks=self._effect_locks(item)
        def qualifies(points):
            xyz=points@inverse[:3,:3].T+inverse[:3,3]
            allowed=eligible_fields(fields,xyz)
            # Keep the established MASK invalid-data protection for its native
            # copied segmentation even in overlay-only mode.
            from piriview.segmentation.effects import locked_at
            allowed &= ~locked_at(xyz,locks)
            return allowed
        return qualifies
