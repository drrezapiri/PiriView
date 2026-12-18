"""Deterministic camera-orbit MP4 export for the renderer child."""
from pathlib import Path
import shutil
import subprocess

import numpy as np


class VideoExportCancelled(Exception):
    pass


def _ffmpeg_executable():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError, OSError):
        executable = shutil.which('ffmpeg')
        if executable:
            return executable
        raise RuntimeError('MP4 export needs the 3D video component. Reinstall PiriView with 3D support.')


def _camera_state(camera):
    return (camera.GetPosition(), camera.GetFocalPoint(), camera.GetViewUp(),
            camera.GetParallelProjection(), camera.GetParallelScale(), camera.GetViewAngle())


def _restore_camera(camera, state):
    position, focus, up, parallel, scale, angle = state
    camera.SetPosition(*position); camera.SetFocalPoint(*focus); camera.SetViewUp(*up)
    camera.SetParallelProjection(parallel); camera.SetParallelScale(scale); camera.SetViewAngle(angle)


def export_rotation_video(scene, path, *, duration=8., fps=30, direction=1, size=None,
                          center=None, progress=None, cancelled=None):
    """Render one complete orbit with stable frame spacing and restore the view."""
    duration = float(duration); fps = int(fps); direction = int(direction)
    if not 1 <= duration <= 120 or not 5 <= fps <= 60 or direction not in (-1, 1):
        raise ValueError('Invalid rotation-video settings')
    frames = max(2, round(duration * fps))
    output = Path(path)
    if output.suffix.lower() != '.mp4':
        output = output.with_suffix('.mp4')
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.stem + '.tmp.mp4')
    temporary.unlink(missing_ok=True)
    window = scene.window
    original_size = tuple(window.GetSize())
    width, height = original_size if size is None else tuple(map(int, size))
    width, height = max(2, width - width % 2), max(2, height - height % 2)
    camera = scene.renderer.GetActiveCamera(); original_camera = _camera_state(camera)
    command = [_ffmpeg_executable(), '-y', '-loglevel', 'error', '-f', 'rawvideo',
        '-pix_fmt', 'rgb24', '-s:v', f'{width}x{height}', '-r', str(fps), '-i', 'pipe:0',
        '-an', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(temporary)]
    process = None
    try:
        if center is not None:
            from piriview.three_d.interaction import set_camera_rotation_center
            set_camera_rotation_center(camera, center)
        window.SetSize(width, height)
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        for index in range(frames):
            if cancelled is not None and cancelled():
                raise VideoExportCancelled()
            pixels = np.ascontiguousarray(scene.capture(), dtype=np.uint8)
            if pixels.shape != (height, width, 3):
                raise RuntimeError('The 3D renderer returned an unexpected video frame size')
            process.stdin.write(pixels.tobytes())
            camera.Azimuth(direction * 360. / frames)
            scene.renderer.ResetCameraClippingRange()
            if progress is not None:
                progress(index + 1, frames)
        process.stdin.close(); process.stdin = None
        stderr = process.communicate()[1]
        if process.returncode:
            raise RuntimeError('Could not encode MP4: ' + stderr.decode(errors='replace').strip())
        temporary.replace(output)
        return output
    except VideoExportCancelled:
        if process is not None:
            process.terminate(); process.wait(timeout=5)
        temporary.unlink(missing_ok=True)
        raise
    except (OSError, BrokenPipeError) as error:
        if process is not None:
            process.kill(); process.wait(timeout=5)
            detail = process.stderr.read().decode(errors='replace').strip() if process.stderr else ''
        else:
            detail = ''
        temporary.unlink(missing_ok=True)
        raise RuntimeError('Could not export MP4' + (': ' + detail if detail else '')) from error
    except Exception:
        if process is not None and process.returncode is None:
            process.kill(); process.wait(timeout=5)
        temporary.unlink(missing_ok=True)
        raise
    finally:
        _restore_camera(camera, original_camera)
        window.SetSize(*original_size)
        scene.renderer.ResetCameraClippingRange(); window.Render()
