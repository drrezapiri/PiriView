# 34.2   Predict duration and frame count

**Duration** accepts 1–120 seconds in tenths. **Frame rate** accepts 5–60 whole frames per second. These fields determine the exported turn independently of Preview speed. The initial values are 8 seconds and 30 fps.

1. Multiply duration by fps. PiriView rounds the product to the nearest integer, using the even integer at an exact half, with a minimum of two frames.
2. Divide 360° by the frame count to find the step. The direction sets its sign. The first frame uses the starting camera. After every capture the camera advances by one step.
3. The file lasts frame count divided by fps. The last captured angle is one step short of 360°. Returning to the first frame supplies that final step. There is no extra duplicate endpoint.

| Inputs | Consequence |
|---|---|
| 8 s at 30 fps | 240 frames. Clockwise steps of 1.5°. Frames 0, 120 and 239 are at 0°, −180° and −358.5° relative to the start. |
| 4 s at 15 fps | 60 frames. A 6° step. Frame 59 is 354° around the turn. |
| 1.5 s at 15 fps | 22.5 rounds to 22 frames. Actual duration is about 1.467 s. |

**Resolution** offers Current window, 720p (1280 × 720) and 1080p (1920 × 1080). Current window uses the render area. Odd dimensions round down to even pixels with a minimum of two. Both presets are 16:9. A narrower view can crop the sides. Rehearse at the intended shape.

For smoother motion choose more frames per turn. For a slower turn increase duration. Neither setting changes source detail. [Save an MP4](writefilm.md)
