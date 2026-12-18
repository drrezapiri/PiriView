"""Dataset discovery and loading boundary for modular PiriView."""

from .models import (
    DicomDiscoveryResult,
    DicomInstanceDescriptor,
    DicomSeriesDescriptor,
    LoadedImageDataset,
)

def __getattr__(name):
    # Importing a geometry/model module must not eagerly construct the service
    # dependency graph (fusion sampling consumes those lower-level modules).
    if name == "ImagingService":
        from .service import ImagingService
        return ImagingService
    raise AttributeError(name)

__all__ = [
    "DicomDiscoveryResult",
    "DicomInstanceDescriptor",
    "DicomSeriesDescriptor",
    "LoadedImageDataset",
    "ImagingService",
]
