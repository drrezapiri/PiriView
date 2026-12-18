"""Imaging-owned, explicit original-value calibration; never changes pixel bytes.

SUVbw uses matching activity/dose reference times (DICOM PS3.3 C.8.9).
Only a single static calibration is supported; ambiguous/dynamic data stay unknown.
"""
from dataclasses import dataclass, astuple
from datetime import datetime
import math
from piriview.core.quantities import ValueSemantics


def calibration_matches_modality(modality, calibration):
    """Known CT and PT identities cannot be changed by a unit declaration."""
    if calibration is None:
        return True
    if type(calibration) is not QuantitativeCalibration:
        return False
    kind = str(modality or '').upper()
    return not ((kind == 'CT' and calibration.kind != 'ct_hu') or
                (kind in ('PT', 'PET') and calibration.kind != 'pet_suvbw'))


@dataclass(frozen=True)
class QuantitativeCalibration:
    kind: str
    basis: str
    reviewed_by: str
    source_unit: str = "HU"
    weight_kg: float = 0.
    dose_bq: float = 0.
    half_life_s: float = 0.
    elapsed_s: float = 0.
    decay_reference: str = "ADMIN"
    tracer: str = "unknown"
    method: str = "original_scalar_v1"

    def __post_init__(self):
        if self.kind not in ("ct_hu", "pet_suvbw") or self.method != "original_scalar_v1":
            raise ValueError("Unsupported quantitative calibration")
        for text in (self.basis, self.reviewed_by):
            if type(text) is not str or not text.strip() or len(text) > 512 or any(ord(c)<32 for c in text):
                raise ValueError("Calibration requires a bounded source/evidence note and reviewer")
        if self.tracer not in ("unknown", "FDG", "other") or self.decay_reference not in ("ADMIN", "START"):
            raise ValueError("Unsupported tracer or decay reference")
        for value in (self.weight_kg,self.dose_bq,self.half_life_s,self.elapsed_s):
            if type(value) not in (float,int) or not math.isfinite(value) or value<0:
                raise ValueError("Calibration inputs must be finite and nonnegative")
        if self.kind == "ct_hu":
            if self.source_unit != "HU" or any((self.weight_kg,self.dose_bq,self.half_life_s,self.elapsed_s)) or self.tracer != "unknown":
                raise ValueError("HU declaration cannot contain PET calibration")
        elif self.source_unit == "BQML":
            if not (0<self.weight_kg<=1000 and 0<self.dose_bq<=1e13 and 0<self.half_life_s<=1e10 and self.elapsed_s<=604800):
                raise ValueError("BQML requires weight, net administered dose, half-life and matching elapsed time")
            if self.decay_reference == "ADMIN" and self.elapsed_s != 0:
                raise ValueError("ADMIN values already refer to injection time; elapsed time must be zero")
        elif self.source_unit != "SUVbw" or any((self.weight_kg,self.dose_bq,self.half_life_s,self.elapsed_s)):
            raise ValueError("Declare verified SUVbw or supply BQML calibration")
        if not math.isfinite(self.factor) or self.factor <= 0:
            raise ValueError("Invalid SUV scale")

    @property
    def factor(self):
        if self.source_unit != "BQML":
            return 1.
        exponent=self.elapsed_s/self.half_life_s
        if exponent>1000:
            return math.inf
        return self.weight_kg*1000/self.dose_bq * 2.**exponent

    @property
    def semantics(self):
        # Describe resident pixels, not the separately calculated SUV output.
        if self.kind == "ct_hu":
            return ValueSemantics("attenuation", "HU", "HU", (self.basis,))
        if self.source_unit == "BQML":
            return ValueSemantics("activity_concentration", "Bq/mL", "Bq/mL", (self.basis,))
        return ValueSemantics("SUVbw", "SUVbw", "SUVbw (g/mL)", (self.basis,))

    def record(self):
        return astuple(self)

    @classmethod
    def from_record(cls, value):
        if type(value) is not tuple or len(value)!=11:
            raise ValueError("Invalid calibration record")
        return cls(*value)


def _datetime(ds, date_key, time_key, datetime_key=None):
    from pydicom.valuerep import DT
    raw=str(getattr(ds,datetime_key,"") or "") if datetime_key else ""
    if not raw:
        date=str(getattr(ds,date_key,"") or "")
        time=str(getattr(ds,time_key,"") or "")
        # Missing seconds/timezones are not silently completed.
        if len(date)!=8 or len(time.split('.')[0])!=6:
            raise ValueError("Incomplete quantitative timestamp")
        raw=date+time+str(getattr(ds,'TimezoneOffsetFromUTC','') or '')
    if len(raw.split('.')[0].split('+')[0].split('-')[0])<14:
        raise ValueError("Incomplete quantitative timestamp")
    return DT(raw)


def dicom_pet_calibration(ds, units):
    """Conservative classic static PET support; return None for missing evidence."""
    try:
        if not units.consistent or getattr(ds,'NumberOfFrames',1)!=1:
            return None
        series=tuple(str(v) for v in getattr(ds,'SeriesType',()))
        if not series or series[0] not in ('STATIC','WHOLE BODY'):
            return None
        sequence=getattr(ds,'RadiopharmaceuticalInformationSequence',())
        if len(sequence)!=1:
            return None
        radio=sequence[0]
        name=str(getattr(radio,'Radiopharmaceutical','')).strip().upper()
        tracer='FDG' if name in ('FDG','18F-FDG','F-18 FDG','FLUORODEOXYGLUCOSE F18') else 'unknown'
        basis='DICOM applied rescale and static PET metadata; PS3.3 C.8.9'
        if units.code=='GML' and units.suv_type=='BW':
            return QuantitativeCalibration('pet_suvbw',basis,'DICOM metadata','SUVbw',tracer=tracer)
        corrected={str(v) for v in getattr(ds,'CorrectedImage',())}
        decay=str(getattr(ds,'DecayCorrection',''))
        if units.code!='BQML' or not {'ATTN','DECY'}<=corrected or decay not in ('START','ADMIN'):
            return None
        # Require explicit rescale evidence; no unapplied RWVM/vendor factor.
        if not math.isfinite(float(ds.RescaleSlope)) or float(ds.RescaleSlope)<=0 or not math.isfinite(float(ds.RescaleIntercept)):
            return None
        elapsed=0.
        if decay=='START':
            start=_datetime(ds,'SeriesDate','SeriesTime')
            acquisition=_datetime(ds,'AcquisitionDate','AcquisitionTime','AcquisitionDateTime')
            if start!=acquisition:
                return None  # reconstructed series/multiple bed timestamps need review
            injection=_datetime(radio,'InjectionDateNotDefined','RadiopharmaceuticalStartTime','RadiopharmaceuticalStartDateTime')
            if (start.tzinfo is None)!=(injection.tzinfo is None):
                return None
            elapsed=(start-injection).total_seconds()
        return QuantitativeCalibration('pet_suvbw',basis,'DICOM metadata','BQML',
            float(ds.PatientWeight),float(radio.RadionuclideTotalDose),float(radio.RadionuclideHalfLife),elapsed,decay,tracer)
    except (AttributeError,ValueError,TypeError,OverflowError,ZeroDivisionError):
        return None
