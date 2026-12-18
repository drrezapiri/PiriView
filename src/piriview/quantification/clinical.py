"""CT ranges and body-weight PET metrics on immutable, explicitly calibrated inputs.

SUVpeak v1: maximum mean over 1 mL spheres centred on region lattice centres.
Integral uses fixed 1 mm physical midpoint quadrature, linear source values, full
sphere support (including outside the mask), never a cropped/renormalized sphere.
This is a declared research method, not an assertion of PERCIST conformance.
"""
from dataclasses import dataclass, astuple
import math
import numpy as np
from piriview.imaging.calibration import QuantitativeCalibration
from .models import CalculationError, CalculationCancelled
from .engine import _chunks, sampled
from .spatial import points_for, linear_samples


def validate_range(bounds):
    if bounds is not None and (type(bounds) is not tuple or len(bounds) != 3
            or bounds[2] not in ('source','SUVbw')
            or any(type(v) not in (float,int) or not math.isfinite(v) for v in bounds[:2])
            or not -1e12 <= bounds[0] <= bounds[1] <= 1e12):
        raise ValueError("Use a finite inclusive source range with minimum ≤ maximum")


@dataclass(frozen=True)
class ClinicalOptions:
    ct_low: float = -29.
    ct_high: float = 150.
    ct_name: str = "Muscle range"
    pet_region: str = "selected_region"
    pet_threshold: float = 2.5
    method: str = "clinical_v2"
    primary_range: tuple | None = None
    secondary_range: tuple | None = None

    def __post_init__(self):
        if any(type(v) not in (float,int) or not math.isfinite(v) for v in (self.ct_low,self.ct_high,self.pet_threshold)):
            raise ValueError("Ranges must be finite")
        if not -1e6<=self.ct_low<=self.ct_high<=1e6 or self.pet_threshold<0:
            raise ValueError("Invalid quantitative range")
        if self.pet_region not in ('selected_region','absolute_suv','percent_max') or self.method not in ('clinical_v1','clinical_v2'):
            raise ValueError("Unsupported clinical method")
        if self.pet_region=='percent_max' and not 0<self.pet_threshold<=100:
            raise ValueError("Relative threshold must be greater than zero and at most 100 percent")
        if type(self.ct_name) is not str or not self.ct_name.strip() or len(self.ct_name)>128:
            raise ValueError("Invalid CT range name")
        for bounds in (self.primary_range, self.secondary_range):
            validate_range(bounds)
        if self.method == 'clinical_v1' and (self.primary_range or self.secondary_range):
            raise ValueError("Legacy method cannot contain source filters")

    def record(self):
        # Preserve legacy request keys and immutable result digests exactly.
        return astuple(self)[:6] if self.method == 'clinical_v1' else astuple(self)

    @classmethod
    def from_record(cls, value):
        if type(value) is not tuple or len(value) not in (6,8):
            raise ValueError("Invalid clinical options")
        if (len(value)==6 and value[5]!="clinical_v1") or (len(value)==8 and value[5]!="clinical_v2"):
            raise ValueError("Clinical options record does not match its method")
        return cls(*value)


@dataclass(frozen=True)
class ClinicalSampling:
    options: ClinicalOptions
    calibration: QuantitativeCalibration | None
    source_range: tuple | None = None

    def __post_init__(self):
        if type(self.options) is not ClinicalOptions or (self.calibration is not None and type(self.calibration) is not QuantitativeCalibration):
            raise ValueError("Invalid clinical sampling")
        validate_range(self.source_range)
        if self.options.method=="clinical_v1" and self.source_range is not None:
            raise ValueError("Legacy clinical sampling cannot contain source filters")

    def record(self):
        record = (self.options.record(),self.calibration.record() if self.calibration else None)
        return (*record, self.source_range) if self.options.method == "clinical_v2" else record

    @classmethod
    def from_record(cls, value):
        if type(value) is not tuple or len(value) not in (2,3):
            raise ValueError("Invalid clinical record")
        options=ClinicalOptions.from_record(value[0])
        if (len(value)==2) != (options.method=="clinical_v1"):
            raise ValueError("Clinical sampling record does not match its method")
        return cls(options,QuantitativeCalibration.from_record(value[1]) if value[1] is not None else None, value[2] if len(value)==3 else None)


def recorded_clinical(spec):
    result={}
    rows=dict(spec.extensions).get('clinical_sampling_v1',())
    for row in rows:
        if type(row) is not tuple or len(row)!=4 or tuple(row[:3]) not in spec.bindings or tuple(row[:3]) in result:
            raise ValueError("Invalid clinical binding")
        result[tuple(row[:3])]=ClinicalSampling.from_record(row[3])
    return result


def _sphere_offsets():
    radius=(3*1000/(4*math.pi))**(1/3)
    points=np.stack(np.meshgrid(*(np.arange(-6.,7.),)*3,indexing='ij'),axis=-1).reshape(-1,3)
    return points[np.sum(points*points,axis=1)<=radius*radius]


def legacy_suv_peak(binding, inputs, limits, cancel, factor):
    offsets=_sphere_offsets()
    total=0; best=-math.inf
    inverse = np.linalg.inv(binding.source_grid.matrix[:3,:3])
    radius = (3*1000/(4*math.pi))**(1/3)
    extent = radius*np.linalg.norm(inverse,axis=1)
    upper = np.asarray(binding.source_grid.shape_zyx[::-1])-1
    # No volume-sized candidate, coordinate or convolution arrays.
    if len(offsets)*400+2**20>limits.max_work_bytes:
        raise CalculationError('resource_limit')
    for start,stop,labels in _chunks(inputs,limits,cancel):
        indices=np.flatnonzero(labels==binding.request.volume.label_value)+start
        total+=len(indices)*len(offsets)
        if total>32*1024**2:
            raise CalculationError('resource_limit')
        centres=points_for(inputs.region_grid,indices)
        if binding.request.spatial:
            centres=binding.request.spatial.transform.points(centres)
        for centre in centres:
            if cancel and cancel():
                raise CalculationCancelled()
            index = inverse @ (centre-binding.source_grid.matrix[:3,3])
            if np.any(index-extent < -1e-7) or np.any(index+extent > upper+1e-7):
                raise CalculationError('incomplete_peak_sphere_coverage')
            values,covered=linear_samples(binding.source.values,binding.source_grid,centre+offsets)
            if not covered.all():
                raise CalculationError('incomplete_peak_sphere_coverage')
            if not np.isfinite(values).all():
                raise CalculationError('nonfinite_peak_sphere')
            mean=float(np.mean(values))*factor
            if not math.isfinite(mean):
                raise CalculationError('numeric_overflow')
            best=max(best,mean)
    if not math.isfinite(best):
        raise CalculationError('empty_region')
    return best


def calculate_clinical(binding, inputs, scope, limits, cancel, requested, progress=None):
    requested=set(requested); output={}; reasons={}
    clinical=binding.request.clinical
    filtered = {k for k in requested if k.startswith('filtered_')}
    if filtered:
        from .source_range import calculate_range
        output, reasons = calculate_range(binding, inputs, scope, limits, cancel, filtered)
    requested -= filtered
    if not requested:
        return output, reasons
    clinical_output, clinical_reasons = _calculate_calibrated(binding, inputs, scope, limits, cancel, requested, progress)
    output.update(clinical_output); reasons.update(clinical_reasons)
    return output, reasons


def _calculate_calibrated(binding, inputs, scope, limits, cancel, requested, progress=None):
    output={}; reasons={}
    clinical=binding.request.clinical
    if clinical is None or clinical.calibration is None:
        return {},{k:'calibration_required' for k in requested}
    calibration=clinical.calibration; options=clinical.options
    ct={k for k in requested if k.startswith('ct_')}; pet=requested-ct
    for group,kind in ((ct,'ct_hu'),(pet,'pet_suvbw')):
        if calibration.kind!=kind:
            reasons.update({k:'incompatible_calibration' for k in group})
    active=requested-reasons.keys()
    if not active:
        return {},reasons
    if inputs.source is None:
        return {},{k:'no_source' for k in requested}
    count=finite=outside=in_range=0; sums=[]; maximum=-math.inf
    factor=calibration.factor
    try:
        for start,stop,labels in _chunks(inputs,limits,cancel):
            if progress: progress(.1 + .15*start/inputs.labels.size)
            selected=labels==binding.request.volume.label_value
            count+=int(selected.sum())
            values,covered,precision=sampled(inputs,start,stop,selected)
            if precision or (values.dtype.kind in 'iu' and values.size and (int(values.min())<-(2**53) or int(values.max())>2**53)):
                raise CalculationError('numeric_precision_unsupported')
            outside+=int((~covered).sum())
            values=values[covered & np.isfinite(values)].astype(np.float64)
            with np.errstate(over='raise',invalid='raise'):
                values=values*factor
                finite+=len(values)
                if len(values):
                    maximum=max(maximum,float(values.max()))
                    sums.append(float(np.sum(values,dtype=np.float64)))
                    in_range+=int(np.count_nonzero((values>=options.ct_low)&(values<=options.ct_high)))
        if outside:
            raise CalculationError('incomplete_coverage')
        if not count:
            applicable = {'ct_range_count'}
            if scope.kind in ('native_slice','measurement_plane','oblique_plane'):
                applicable.add('ct_range_area_mm2')
            if scope.kind in ('volume','native_stack'):
                applicable.add('ct_range_volume_mm3')
                applicable.update(('pet_volume_ml','pet_uptake_volume'))
                if calibration.tracer == 'FDG':
                    applicable.update(('pet_mtv_ml','pet_tlg'))
            for k in active & applicable:
                output[k]=0 if k=='ct_range_count' else 0.
        if not finite:
            raise CalculationError('empty_region' if not count else 'no_finite_samples')
        mean=math.fsum(sums)/finite
        if not math.isfinite(mean):
            raise CalculationError('numeric_overflow')
        plane=scope.kind in ('native_slice','measurement_plane','oblique_plane')
        volume=scope.kind in ('volume','native_stack')
        if ct & active:
            output.update(ct_range_count=in_range,ct_range_fraction=in_range/finite)
            if plane:
                output['ct_range_area_mm2']=in_range*math.hypot(*np.cross(scope.row_step_mm,scope.column_step_mm))
            if volume:
                output['ct_range_volume_mm3']=in_range*abs(float(np.linalg.det(inputs.region_grid.matrix[:3,:3])))
            if finite<count:
                for k in ('ct_range_area_mm2','ct_range_volume_mm3'):
                    output.pop(k,None);reasons[k]='nonfinite_region'
        if pet & active:
            output.update(suvbw_mean=mean,suvbw_max=maximum)
            if 'suvbw_peak' in active and scope.kind=='volume':
                try:
                    from .peak import suv_peak
                    peak = legacy_suv_peak if options.method == 'clinical_v1' else suv_peak
                    kwargs = {'progress': lambda value: progress(.25 + .65*value)} if progress and options.method != 'clinical_v1' else {}
                    output['suvbw_peak']=peak(binding,inputs,limits,cancel,factor,**kwargs)
                except CalculationError as error:
                    reasons['suvbw_peak']=error.reason
            if progress: progress(.9)
            metabolic=active & {'pet_mtv_ml','pet_tlg','pet_volume_ml','pet_uptake_volume'}
            if calibration.tracer!='FDG':
                reasons.update({k:'fdg_confirmation_required' for k in metabolic & {'pet_mtv_ml','pet_tlg'}})
            if metabolic and volume:
                if finite<count:
                    reasons.update({k:'nonfinite_region' for k in metabolic})
                else:
                    threshold=(options.pet_threshold if options.pet_region=='absolute_suv' else maximum*options.pet_threshold/100 if options.pet_region=='percent_max' else -math.inf)
                    n=0; totals=[]
                    for start,stop,labels in _chunks(inputs,limits,cancel):
                        if progress: progress(.9 + .1*start/inputs.labels.size)
                        values,covered,_=sampled(inputs,start,stop,labels==binding.request.volume.label_value)
                        values=values.astype(np.float64)*factor
                        chosen=values[values>=threshold]
                        n+=len(chosen);totals.append(float(np.sum(chosen)))
                    voxel_ml=abs(float(np.linalg.det(inputs.region_grid.matrix[:3,:3])))/1000
                    output['pet_mtv_ml']=n*voxel_ml
                    output['pet_tlg']=math.fsum(totals)*voxel_ml
                    output['pet_volume_ml']=output['pet_mtv_ml']
                    output['pet_uptake_volume']=output['pet_tlg']
        if scope.kind=='measurement_slab':
            reasons.update({k:'not_applicable_to_scope' for k in active})
        for k in active:
            if k not in output and k not in reasons:
                reasons[k]='not_applicable_to_scope'
            if k in output and not math.isfinite(output[k]):
                reasons[k]='numeric_overflow'
    except (CalculationError,OverflowError,FloatingPointError) as error:
        reason=error.reason if isinstance(error,CalculationError) else 'numeric_overflow'
        reasons.update({k:reason for k in active if k not in output})
    return {k:v for k,v in output.items() if k in active and k not in reasons},{k:v for k,v in reasons.items() if k in requested}
