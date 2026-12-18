# 35.7   Check the pictures as well as the file

Open the saved MP4 in an independent player. Check the duration bar, seek to halfway and play through the last second. Look for motion inside the picture. A changing direction cube alone cannot prove that a segmentation was rendered.

![Figure 151. The settled scene before the presentation export. Compare this with the first video frame. The output changes to widescreen.](../assets/manual/z-hero.png)

If FFmpeg tools are installed, run these optional checks in the output directory after renaming a copy to Demo.mp4. The first describes the file and counts decoded frames. The second decodes the video to a discard sink.

- `ffprobe -v error -count_frames -show_streams -show_format Demo.mp4`

- `ffmpeg -v error -xerror -i Demo.mp4 -f null -`

Look for h264, yuv420p and MP4, then compare width, height, avg_frame_rate, nb_read_frames and duration. For the [presentation](finalfilm.md) expect 1280 × 720, 30/1, 240 and 8 seconds. Films 1–5 each gave 840 × 620, 15/1, 60 and 4 seconds.

All six direct PiriView exports decoded. The check sampled the central region of every frame for visible detail and change between neighbours, excluding the cube and legend. The illustrated starts, half turns and ends were inspected separately. These checks cover the synthetic recordings. They cannot establish accuracy for another scene.

[If playback fails](filmfail.md) · [Frame arithmetic](timing.md)
