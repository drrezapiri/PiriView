"""Inspect the six finished MP4s using system ffprobe and ffmpeg independently."""
import json
from pathlib import Path
import subprocess
import sys

import numpy as np
from PIL import Image


def inspect(root, k):
    stem = 'exercise'+str(k) if k < 6 else 'PiriView_3D_Demonstration'
    path = root/(stem+'.mp4')
    count, fps, width, height = (60, 15, 840, 620) if k < 6 else (240, 30, 1280, 720)
    info = json.loads(subprocess.check_output([
        'ffprobe', '-v', 'error', '-count_frames', '-show_streams', '-show_format', '-of', 'json', path]))
    stream, = info['streams']
    assert 'mp4' in info['format']['format_name'].split(',')
    assert stream['codec_name'] == 'h264' and stream['pix_fmt'] == 'yuv420p'
    assert (stream['width'], stream['height']) == (width, height)
    assert int(stream['nb_read_frames']) == count and stream['avg_frame_rate'] == f'{fps}/1'
    assert float(info['format']['duration']) == count / fps
    with subprocess.Popen(['ffmpeg', '-xerror', '-v', 'error', '-i', path,
                           '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-'], stdout=subprocess.PIPE) as p:
        views = []
        for i in range(count):
            frame = np.frombuffer(p.stdout.read(width*height*3), np.uint8).reshape(height, width, 3)
            # Ignore the bottom-left orientation cube and the right-hand legend.
            crop = frame[height//8:7*height//8:4, width//4:3*width//4:4].astype(float)
            assert crop.std() > 12 and (crop.max(axis=2) > 65).mean() > .02, (k, i)
            views.append(crop)
            if i in (0, count//2, count-1):
                Image.fromarray(frame).save(root/'raw'/f'clip{k}-{i}.png')
        assert not p.stdout.read() and p.wait() == 0
    changes = np.abs(np.diff(views, axis=0)).mean(axis=(1, 2, 3))
    opposite = np.abs(views[0]-views[count//2]).mean()
    assert opposite > 3 and changes.min() > .02
    print(stem, width, height, count, fps, 'min adjacent / half turn', changes.min(), opposite)


if __name__ == '__main__':
    for number in range(1, 7):
        inspect(Path(sys.argv[1]), number)
