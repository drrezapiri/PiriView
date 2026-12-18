# 34.3   Save, cancel and check an MP4

1. In **Animation** choose [direction and centre](previewspin.md), Duration, Frame rate and Resolution. Pause at the desired start. Leave the cube visible. Check any legend, clip and crop. Hide editing handles.
2. Select **Save rotation video**. In **Save 3D rotation video** choose a writable destination and an unused name ending in .mp4. Cancelling the file chooser starts no export.
3. Watch **Rendering 3D rotation video…**. Progress counts frames rendered and fed to the encoder. Wait for final encoding. Wall time can exceed playback duration. Choose **Cancel** to request a stop between frames. Check for **3D video export cancelled.**
4. Look for **Saved 3D rotation video** and the filename. Open that file in a player. Check the [actual pictures and timing](playback.md). There is no automatic player step.

**During export** PiriView suspends a running preview, hides the picked-centre marker, temporarily resizes the render area and draws each angle. It restores camera, size and marker afterward and resumes a previously running preview. Other visible scene aids can be recorded.

**File handling.** A missing or different suffix becomes .mp4. A sibling named like Branch.tmp.mp4 is cleared for temporary output. Success replaces Branch.mp4. A normal cancellation removes the temporary file. Protect earlier versions by using a fresh stem. Avoid simultaneous saves under one name.

**Encoding.** The renderer supplies RGB frames to FFmpeg. The output is silent H.264 via libx264, yuv420p in MP4 with fast start. There are no codec, bitrate, quality slider, audio, alpha or custom background controls. The desktop and side panels are outside the movie.

[Try a single branch](branchfilm.md) · [Encoder errors](filmfail.md)
