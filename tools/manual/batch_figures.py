"""Lossless excerpts from the Batch replay. Coordinates are in Qt pixels at 100%."""
from pathlib import Path
import sys
from PIL import Image

# Use uncropped panels where possible. Separate details keep controls legible on A4.
PANELS = {
    'project': None, 'sources': (9, 33, 606, 224), 'preview': None,
    'ready': (5, 400, 972, 488), 'tree': (10, 134, 478, 291),
    'filter': (779, 94, 1533, 132), 'schema': None, 'review': (0, 0, 300, 439),
    'reviewed': (1119, 0, 1518, 78), 'audited': (0, 0, 294, 219),
    'dataset': None, 'draft': (3, 0, 675, 139), 'clone': None,
    'published': (4, 0, 471, 103), 'advanced': None,
    'addmenu': None,
    'channels': (0, 0, 620, 181),
    'items': None,
    'labels': None,
    'values': (0, 0, 620, 73),
    'history': (6, 6, 412, 60),
    'quant': (0, 0, 798, 137),
    'selection': (0, 0, 290, 220),
    'two': (10, 64, 495, 269),
    'calcbuttons': (0, 157, 977, 380),
    'single': (2, 146, 534, 282),
    'stack': (3, 123, 537, 283),
    'metrics': (21, 111, 692, 374),
    'distribution': (25, 111, 677, 265),
    'geometry': (25, 114, 678, 344),
    'special': (20, 347, 811, 700),
    'bins': (0, 0, 535, 174),
    'clinical': (12, 95, 585, 289),
    'uptake': (12, 296, 540, 417),
    'ranges': (12, 146, 531, 321),
    'blankpair': (0, 0, 558, 191),
    'map0': (11, 47, 1088, 143),
    'suggest2': (11, 47, 604, 117),
    'map2': (11, 47, 1088, 143),
    'pairs': (3, 42, 543, 192),
    'override': (604, 46, 1090, 146),
    'comparisonoptions': (6, 133, 594, 299),
    'individual': (1, 25, 763, 235),
    'distances': (763, 25, 1326, 235),
    'macro': (0, 25, 750, 116),
    'micro': (0, 355, 697, 565),
    'exclusions': (798, 25, 1538, 115),
    'finished': (5, 466, 1015, 658),
    'cancelled': (0, 0, 500, 151),
    'failed': (0, 0, 475, 132),
    'changed': (0, 0, 593, 132),
    'export': (0, 0, 994, 180),
    'percase': None,
    'native': None,
    'quantdone': (0, 0, 345, 152),
    'matchhistory': (6, 405, 1016, 465),
    'allocated': (6, 5, 865, 163),
    'pending': None,
    'assign': (6, 281, 515, 408),
    'allocation': (6, 405, 665, 663),
    'handout': (0, 51, 540, 348),
    'reviewer': (0, 0, 600, 158),
    'workbuttons': (0, 375, 600, 490),
    'returning': None,
    'gather': (7, 66, 711, 163),
    'gatherbuttons': (450, 577, 899, 650),
    'inference': (0, 43, 675, 145),
    'trust': (0, 300, 676, 381),
    'inferjob': (2, 417, 996, 487),
    'output': (0, 726, 505, 765),
    'viewer': (187, 118, 612, 378),
    'sliceb': (244, 135, 638, 340),
    'slicec': (244, 135, 638, 340),
    'blank': (0, 0, 620, 142),
    'contents': (9, 225, 588, 376),
    'evidence': (0, 39, 373, 281),
    'matches': (3, 5, 640, 156),
}


SOURCES = {
    'distances': 'individual', 'allocation': 'allocated', 'workbuttons': 'reviewer',
    'gatherbuttons': 'gather', 'trust': 'inference', 'inferjob': 'inference', 'output': 'inference',
}


# Split wide rows at column boundaries. Stack the complete left and right
# sections in reading order. Never resample the text or redraw controls.
SPLIT = {'map0': 593, 'map2': 593}


def build(raw, destination):
    destination.mkdir(parents=True, exist_ok=True)
    for name, bounds in PANELS.items():
        source = SOURCES.get(name, name)
        with Image.open(raw / (source + '.png')) as im:
            if bounds:
                x, y, right, bottom = bounds
                assert 0 <= x < right <= im.width and 0 <= y < bottom <= im.height, name
                im = im.crop(bounds)
            if name in SPLIT:
                x = SPLIT[name]
                detail = Image.new('RGB', (x, im.height * 2 + 8), 'white')
                detail.paste(im.crop((0, 0, x, im.height)), (0, 0))
                detail.paste(im.crop((x, 0, im.width, im.height)), (0, im.height + 8))
                im = detail
            im.convert('RGB').save(destination / ('b-' + name + '.png'), optimize=True)


if __name__ == '__main__':
    build(Path(sys.argv[1]), Path(sys.argv[2]))
