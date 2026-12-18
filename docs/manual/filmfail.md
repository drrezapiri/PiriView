# 36.4   Diagnose still and movie failures

**Save PNG fails.** Use a writable folder and a unique .png name. For **A 3D screenshot must use the .png extension**, remove the other suffix. If the still is already black, [restore the scene](black3d.md) before trying video.

| Message or symptom | What to check |
|---|---|
| MP4 export needs the 3D video component. Reinstall PiriView with 3D support. | Source builds need the optional components in the running environment. PiriView first tries imageio-ffmpeg, then ffmpeg on PATH if discovery fails. A packaged runtime needs its own working encoder. |
| Could not encode MP4 or Could not export MP4 | Read the detailed reason. Check that the selected encoder supports libx264, the directory allows writes and renames, the destination is unlocked and there is room for the temporary output. |
| Invalid rotation-video settings | Return to 8.0 seconds, 30 fps and Clockwise. |
| The 3D renderer returned an unexpected video frame size | Let the scene settle. Retry 720p without resizing during export. Check the driver and available memory. |
| File exists but will not play | Verify completion and check the final file rather than the temporary one. Try an H.264-capable player and [inspect the stream](playback.md). |

**Blank or incomplete turn.** Preview the whole orbit. Check opacity, clipping, target framing and legend. Test one solid label at Current window. A successful encoder cannot recover an empty scene. If length differs, compare actual frame count divided by fps against the [rounded duration](timing.md). Preview speed has no effect on the file.

Use a new name after a failed attempt. An older final file can survive a failed replacement. Keep diagnostics private. [Save procedure](writefilm.md)
