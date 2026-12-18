"""Shared face-connected labeling for Elements and mask post-processing."""
import numpy as np
import SimpleITK as sitk
from .effects import check_cancel


def execute_filter(process, image, cancel_event=None):
    if cancel_event is not None:
        check_cancel(cancel_event)
        process.AddCommand(sitk.sitkProgressEvent,
                           lambda: process.Abort() if cancel_event.is_set() else None)
    try:
        result = process.Execute(image)
    except RuntimeError as error:
        if cancel_event is not None:
            check_cancel(cancel_event)
        raise ValueError("Mask processing failed: " + str(error)) from error
    if cancel_event is not None:
        check_cancel(cancel_event)
    return result


def connected_components(mask, cancel_event=None):
    """4-connected in 2D, 6-connected in 3D; deterministic raster-order IDs."""
    process = sitk.ConnectedComponentImageFilter()
    process.SetFullyConnected(False)
    return execute_filter(process, sitk.GetImageFromArray(mask.astype(np.uint8)), cancel_event)
