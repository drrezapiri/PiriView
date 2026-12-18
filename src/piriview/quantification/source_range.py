"""Optional independent source filters; original whole-region metrics stay intact."""
import math
import numpy as np
from .engine import _chunks, sampled
from .models import CalculationError


def calculate_range(binding,inputs,scope,limits,cancel,requested):
    clinical=binding.request.clinical
    bounds=clinical.source_range if clinical else None
    if bounds is None:
        return {},{k:'source_filter_not_enabled' for k in requested}
    if inputs.source is None:
        return {},{k:'no_source' for k in requested}
    low,high,units=bounds
    calibration=clinical.calibration
    if units=='SUVbw' and (calibration is None or calibration.kind!='pet_suvbw'):
        return {},{k:'calibration_required' for k in requested}
    factor=calibration.factor if units=='SUVbw' else 1.
    count=finite=chosen=0; total=[]; minimum=math.inf; maximum=-math.inf
    try:
        for start,stop,labels in _chunks(inputs,limits,cancel):
            selected=labels==binding.request.volume.label_value
            count+=int(selected.sum())
            values,covered,precision=sampled(inputs,start,stop,selected)
            if not covered.all():raise CalculationError('incomplete_coverage')
            if precision or (values.dtype.kind in 'iu' and values.size and (int(values.min())<-(2**53) or int(values.max())>2**53)):
                raise CalculationError('numeric_precision_unsupported')
            values=values[np.isfinite(values)].astype(float)*factor
            if not np.isfinite(values).all():raise CalculationError('numeric_overflow')
            finite+=len(values)
            values=values[(values>=low)&(values<=high)]
            chosen+=len(values)
            if len(values):
                total.append(float(np.sum(values)))
                minimum=min(minimum,float(values.min()));maximum=max(maximum,float(values.max()))
        output={'filtered_count':chosen}; reasons={}
        if finite:output['filtered_fraction']=chosen/finite
        if chosen:
            output.update(filtered_mean=math.fsum(total)/chosen,filtered_minimum=minimum,filtered_maximum=maximum)
        else:
            reasons.update({k:'no_samples_in_range' for k in ('filtered_mean','filtered_minimum','filtered_maximum')})
        if finite==count:
            if scope.kind in ('volume','native_stack'):
                output['filtered_volume_mm3']=chosen*abs(float(np.linalg.det(inputs.region_grid.matrix[:3,:3])))
            elif scope.kind in ('native_slice','measurement_plane','oblique_plane'):
                output['filtered_area_mm2']=chosen*math.hypot(*np.cross(scope.row_step_mm,scope.column_step_mm))
        else:
            reasons.update({k:'nonfinite_region' for k in ('filtered_volume_mm3','filtered_area_mm2')})
        for k in requested:
            if k not in output and k not in reasons:reasons[k]='no_finite_samples' if k=='filtered_fraction' else 'not_applicable_to_scope'
            if k in output and not math.isfinite(output[k]):reasons[k]='numeric_overflow'
        return {k:v for k,v in output.items() if k in requested and k not in reasons},{k:v for k,v in reasons.items() if k in requested}
    except (CalculationError,OverflowError,FloatingPointError) as error:
        return {},{k:error.reason if isinstance(error,CalculationError) else 'numeric_overflow' for k in requested}
