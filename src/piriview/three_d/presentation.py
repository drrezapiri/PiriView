"""3D presentation exports and orientation aids; no application state owner."""
from datetime import datetime, timezone
import json
from pathlib import Path

import numpy as np


def screenshot_metadata(data, state, *, vtk_version, size):
    from piriview import __version__
    heatmap = data.heatmap_for_state(state)
    return {
        "format": "PiriView 3D screenshot metadata",
        "version": 1,
        "application_version": __version__,
        "vtk_version": str(vtk_version),
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "pixel_size": [int(size[0]), int(size[1])],
        "scene_name": data.name,
        "state": state.to_dict(),
        "quantitative_source": None if heatmap is None else {
            "source_id": heatmap.source_id,
            "name": heatmap.name,
            "units": heatmap.units,
            "minimum": state.heatmap_minimum,
            "maximum": state.heatmap_maximum,
            "colormap": state.heatmap_colormap,
        },
    }


def save_screenshot(path, pixels, metadata):
    """Atomically save RGB pixels with inspectable JSON in a PNG text field."""
    from PIL import Image, PngImagePlugin
    path = Path(path)
    pixels = np.asarray(pixels)
    if path.suffix.lower() != ".png":
        raise ValueError("A 3D screenshot must use the .png extension")
    if pixels.ndim != 3 or pixels.shape[2] != 3 or pixels.dtype != np.uint8:
        raise ValueError("A 3D screenshot needs uint8 RGB pixels")
    encoded = json.dumps(metadata, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    info = PngImagePlugin.PngInfo(); info.add_text("PiriView3D", encoded)
    temporary = path.with_suffix(path.suffix + ".tmp")
    try:
        Image.fromarray(pixels).save(temporary, format="PNG", pnginfo=info)
        temporary.replace(path)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return path


def orientation_cube():
    """Build the scene-LPS direction key without requiring an interactor."""
    import vtk
    cube = vtk.vtkAnnotatedCubeActor()
    cube.SetXPlusFaceText("L"); cube.SetXMinusFaceText("R")
    cube.SetYPlusFaceText("P"); cube.SetYMinusFaceText("A")
    cube.SetZPlusFaceText("S"); cube.SetZMinusFaceText("I")
    cube.GetCubeProperty().SetColor(.25, .3, .38)
    cube.GetTextEdgesProperty().SetColor(.92, .94, .97)
    cube.GetTextEdgesProperty().SetLineWidth(2.)
    return cube


class AnatomicalOrientationMarker:
    """Small LPS-labelled cube captured with the interactive render window."""
    def __init__(self, interactor):
        import vtk
        self.cube = orientation_cube()
        self.widget = vtk.vtkOrientationMarkerWidget()
        self.widget.SetOrientationMarker(self.cube); self.widget.SetInteractor(interactor)
        self.widget.SetViewport(0., 0., .16, .22); self.widget.SetEnabled(1)
        self.widget.InteractiveOff()

    def close(self):
        self.widget.SetEnabled(0); self.widget.SetInteractor(None)
