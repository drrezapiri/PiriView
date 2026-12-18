# 36.1   Check the display and graphics driver

**Installed Windows build.** Close the viewer. Use **Start → PiriView Diagnostics** if supplied with that build. Check which graphics and interactive tests actually ran. Keep diagnostic archives private. Try **Open test scene** on the same display where you intend to work.

**Source install.** Use the [viewer environment](../INSTALLATION.md) with the three_d extra. From the project directory install with `python -m pip install ".[three_d]"` if needed. The extra includes VTK 9.5.2 and imageio-ffmpeg. Run each command separately.

- `python -m piriview.three_d.diagnostic --check --output artifacts/three_d`

- `python -m piriview.three_d.diagnostic --qt-smoke --output artifacts/qt`

- `python -m piriview.three_d.diagnostic --interactive --output artifacts/view`

Look in each output folder for report.json. The first command checks rendered scenes. Look at status, checks, render_window and capabilities. The second briefly opens an interactive test and looks for ready. The last lets you inspect the synthetic scene until you close it. Exit 2 means unavailable, 1 indicates failure. A headless pass does not qualify desktop interaction.

**Windows requires desktop OpenGL 3.2 or newer.** OpenGL ES or desktop 3.0 cannot pass. For **Desktop OpenGL 3.2 could not be created** or **The desktop graphics context cannot be made current**, try a direct session, install the supported vendor driver and restart. On hybrid systems check the adapter assigned to the actual launcher or Python runtime. Retest there. Remote sessions can expose a different driver.

This edition used Linux EGL, Mesa llvmpipe software rendering and desktop OpenGL 4.5. The Qt offscreen session could capture controls but lacked an interactive desktop. No hardware acceleration or Windows graphics result is inferred. [Startup](startfail.md)
