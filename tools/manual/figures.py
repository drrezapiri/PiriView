"""Lay out unscaled Qt captures. Review every crop after a UI change."""
from pathlib import Path
import sys

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter

app = QGuiApplication([])
folder = Path(sys.argv[1])
target = Path(sys.argv[2])
target.mkdir(exist_ok=True, parents=True)


def part(key, *bounds):
    image = QImage(str(folder / (key + '.png')))
    assert not image.isNull(), key
    if bounds:
        assert image.rect().contains(QRect(*bounds)), key
        image = image.copy(*bounds)
    return image


def save(name, *images, labels=()):
    canvas = QImage(sum(i.width() for i in images) + 10*(len(images)-1),
                    max(i.height() for i in images), QImage.Format.Format_RGB32)
    canvas.fill(QColor('#171d24'))
    p = QPainter(canvas)
    x = 0
    for image in images:
        p.drawImage(x, (canvas.height()-image.height())//2, image)
        x += image.width() + 10
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setFont(QFont('DejaVu Sans', 20, QFont.Weight.Bold))
    for n, (x, y) in enumerate(labels, 1):
        p.setBrush(QColor('#8af4e5'))
        p.setPen(QColor('#042232'))
        p.drawEllipse(x-21, y-21, 42, 42)
        p.drawText(QRect(x-21, y-21, 42, 42), Qt.AlignmentFlag.AlignCenter, str(n))
    p.end()
    assert canvas.save(str(target / (name + '.png')))


def first_steps():
    save('local', part('startup', 1066, 860, 294, 40))
    save('overview', part('interface'), labels=[
        (247, 26), (1070, 79), (85, 303), (337, 194), (1325, 151), (1038, 874)])
    save('toolbar', part('interface', 0, 0, 1031, 108))
    save('roles', part('roles'))
    save('preview', part('preview'))
    save('mismatch', part('mismatch', 0, 94, 1160, 217))
    save('window', part('axial', 0, 318, 435, 410), part('contrast', 0, 318, 435, 410))
    save('zoom', part('pan', 0, 0, 856, 465))
    save('reset', part('display', 0, 0, 310, 138))
    save('sync', part('sync'))
    save('pair', part('linked', 183, 109, 865, 744))
    save('targets', part('axial', 108, 142, 612, 229))
    save('ruler', part('ruler', 425, 287, 453, 164))
    save('distance', part('ruler', 1058, 108, 302, 230))
    save('paint', part('paint'))
    save('strokes', part('paint', 501, 595, 212, 151), part('erase', 501, 595, 212, 151))
    save('label', part('erase', 1055, 357, 305, 438))
    save('restored', part('restore', 260, 302, 690, 474))
    save('locate', part('locate'))
    save('menu', part('menu'))
    if (folder / 'search.png').exists():
        save('search', part('search'))



def viewer_figures():
    for key in ('reject', 'links', 'range', 'members', 'oblique', 'pairing', 'mapping',
                'note', 'appearance', 'guidance', 'options', 'reopened', 'cross'):
        save(key, part(key))
    save('study', part('study', 0, 0, 1250, 230))
    save('details', part('details', 0, 0, 720, 340))
    save('singlemap', part('singlemap', 0, 0, 1250, 230))
    save('dependencies', part('context'), part('remove'))
    save('calibrate', part('calibrate', 0, 0, 610, 314))
    save('compare', part('compare', 0, 0, 1040, 685))
    save('rotation', part('turn'), part('lung'))
    save('linked', part('linked', 181, 111, 854, 736))
    save('mpr', part('mpr', 180, 62, 855, 767))
    save('slab', part('slab'), part('mip', 0, 203, 425, 535))
    save('tilted', part('tilted', 0, 0, 425, 554), part('oblique', 940, 35, 310, 357))
    save('confirmct', part('confirmct', 0, 94, 1250, 102))
    save('shifted', part('shifted', 10, 260, 275, 300), part('shifted', 855, 358, 325, 363))
    save('curtain', part('curtain', 212, 150, 783, 650))
    for key in ('ctct', 'petct'):
        save(key, part(key, 0, 0, 1180, 110))
        save(key + '-view', part(key, 2, 111, 287, 553), part(key, 855, 111, 325, 553))
    save('arrow', part('arrow', 225, 297, 580, 440), part('arrow', 1054, 127, 306, 410))
    save('shapes', part('shapes', 490, 395, 355, 410))
    save('square', part('square', 312, 461, 303, 275), part('square', 1054, 122, 306, 270))
    save('magnet', part('magnet', 773, 393, 255, 242), part('handles', 773, 393, 255, 242))
    save('growth', part('grow', 1048, 193, 312, 258), part('smart', 288, 431, 345, 283))
    save('two', part('two', 299, 432, 327, 343), part('two', 1054, 124, 306, 360))


def segmentation_figures():
    def crop(name, x, y, w, h):
        return part(name, x, y, w, h)

    def panel(name, y, height):
        return crop(name, 1060, y, 300, height)

    def repair(name):
        return crop(name, 219, 600, 344, 239)

    def target(name):
        return crop(name, 608, 624, 317, 190)

    def circles(name):
        return crop(name, 380, 330, 377, 190)

    save('family', crop('hierarchy', 219, 303, 707, 539), panel('hierarchy', 518, 218))
    save('labroles', crop('field-import', 10, 98, 928, 128))
    save('segments', crop('labels', 0, 0, 300, 429), crop('labels', 0, 716, 300, 157))
    save('combining', part('combining'))
    save('stroke', crop('initial', 476, 675, 262, 185), crop('correct', 294, 566, 262, 185))
    save('checkplanes', crop('manual-return', 107, 195, 687, 565))
    save('manualsize', crop('initial', 523, 707, 175, 130), panel('initial', 310, 184))
    save('keypair', crop('keyed', 365, 320, 210, 221), panel('keyed', 351, 482))
    save('keyresult', crop('interpolated', 365, 320, 210, 221), panel('interpolated', 410, 358))
    save('brushrange', circles('threshold-brush'), panel('threshold-brush', 316, 255))
    save('limits', *(crop('th-'+name, 372, 334, 379, 174) for name in ('broad', 'narrow', 'pair')))
    save('rangecontrol', panel('th-pair', 350, 205), panel('th-narrow', 350, 205))
    save('alllevels', circles('th-whole'), panel('th-whole', 350, 205))
    save('seedflat', circles('seed-slice'), panel('seed-slice', 342, 325))
    save('ballpair', crop('seed-ball', 369, 335, 195, 184), crop('seed-accepted', 369, 335, 195, 184),
         panel('seed-accepted', 756, 167))
    save('badseed', target('outside'), panel('outside', 774, 154))
    save('seedpanel', crop('smart-panel', 0, 159, 410, 356), crop('smart-panel', 0, 515, 410, 348))
    save('estimate', crop('smart-panel', 0, 513, 410, 249))
    save('manualgrowth', target('smart-mf'), target('smart-mc'))
    save('autogrowth', target('smart-af'), target('smart-ac'))
    save('secondseed', target('two-seeds'), panel('two-seeds', 708, 343))
    save('contactcheck', target('restrict'), panel('restrict', 462, 182))
    save('islandlist', part('element-list'), crop('highlight', 38, 491, 343, 240))
    save('moves', crop('el-move', 0, 334, 300, 183), crop('el-existing', 0, 334, 300, 183))
    save('processpanel', repair('untreated'), panel('untreated', 312, 212))
    for title, op in (('erosion', 'erode'), ('dilation', 'dilate'), ('opening', 'open'),
                      ('closing', 'close'), ('smoothing', 'smooth'), ('filling', 'fill-holes'),
                      ('removing', 'remove-small'), ('largest', 'keep-largest')):
        save(title, repair('untreated'), repair('pp-'+op))
    save('cleanpair', repair('untreated'), repair('cleaned'))
    save('orderedsteps', crop('recipe', 0, 0, 520, 95), crop('recipe', 0, 397, 520, 223))
    save('maskchoose', crop('unmasked', 35, 198, 382, 515), part('mask-dialog'))
    save('cropview', crop('masked', 0, 103, 1050, 969))
    save('advancedmask', part('bundle'))
    save('formatsout', part('write-options'))
    save('exporttree', part('batch-export'))
    save('again', crop('returned', 0, 330, 300, 181), crop('wrote', 0, 748, 300, 125))
    save('rampinputs', crop('setup-ramp', 0, 0, 300, 516), crop('setup-area', 0, 0, 300, 563))
    save('rampresults', crop('table-ramp', 0, 0, 851, 145))
    save('statprefs', part('settings'))
    save('rangedetail', crop('stat-details', 0, 231, 620, 414))
    save('distribute', crop('bins-ramp', 0, 269, 1080, 340))
    save('resultbar', crop('bins-area', 0, 600, 1080, 60))
    save('oldvolume', crop('volume-before', 0, 0, 1000, 150))
    save('newvolume', crop('volume-after', 0, 0, 1000, 150))
    save('labreturn', crop('final-return', 170, 197, 625, 568))


def volume_figures():
    def row(stem, *names):
        save('z-'+stem, *(part(n) if isinstance(n, str) else n for n in names))

    def control(name, height):
        return part('panel-'+name, 0, 0, 510, height)

    row('slice', *(part(n, 183, 109, 860, 850) for n in ('bare', 'stage')))
    row('entry', part('stage', 1048, 118, 312, 303), 'first')
    row('axes', 'fork', 'forkside', 'forktop')
    row('wire', 'wire')
    row('turn', 'front', 'turn')
    row('pivot', control('pivot', 245), 'pivot')
    row('pieces', 'pearl', 'beads')
    row('walls', 'opaque', 'shellcut')
    row('simplify', 'branch', 'silk', 'reduce')
    row('glass', control('nested', 345), 'nested')
    row('input', 'pair-import')
    row('ctpanel', control('tissue', 190), control('mip', 290))
    row('presets', 'tissue', 'lung', 'bone')
    row('density', 'opacity0', 'opacity5', 'opacity100')
    row('rays', 'interactive', 'high')
    row('projections', 'mip', 'minip', 'contrast')
    row('fused', 'composite', 'flowmax')
    row('cap', 'filled')
    row('blend', control('composite', 365), 'flowface')
    row('tilt', control('sloped', 460), 'sloped')
    row('box', control('crop', 218), 'crop')
    row('spectrum', control('rainbow', 635), 'rainbow')
    row('colours', 'narrow', 'hot')
    row('opacity', 'rampvol', 'uniform')
    row('curve', control('curve', 635), 'curve')
    row('texture', 'coarse')
    row('inside', 'inside')
    row('pairbase', 'context', 'rawpairall')
    row('result', part('post-launch', 0, 0, 300, 235), 'postpairall')
    row('defects', 'rawpair', 'postpair')
    row('masked', 'postpairmap')
    row('cavity', 'labraw', 'labopen')
    row('repair', 'labcap', 'fixedcap')
    row('measure', 'ball', 'ghost')
    row('dual', 'both')
    row('animation', control('hero', 407))
    row('hero', 'hero')
    for k in range(1, 7):
        row('film'+str(k), *(f'clip{k}-{i}' for i in ((0, 30, 59) if k < 6 else (0, 120, 239))))


def vessel_figures():
    sources = set()

    def capture(name, *bounds):
        sources.add(name)
        return part(name, *bounds)

    def row(stem, *items, labels=()):
        images = [capture(item) if isinstance(item, str) else capture(*item) for item in items]
        save('v-'+stem, *images, labels=labels)

    row('four', ('aortacompare', 185, 109, 860, 950))
    row('map', 'straightoverview', labels=[(102, 39), (358, 37), (90, 285), (263, 225),
                                         (565, 274), (1315, 226), (1260, 291)])
    row('palette', ('straightmanual', 0, 0, 300, 235), ('straightpoints', 0, 0, 300, 275))
    row('straight', 'straight0', 'straightdone')
    row('bend', 'curve2', 'curvedone')
    row('move', 'mistake', 'repaired')
    row('insert', 'insert', ('inserted', 0, 625, 300, 182))
    row('flex', ('flexible', 0, 449, 300, 218))
    row('ct', 'ctpreview', ('ctresult', 0, 575, 300, 223))
    row('settings', ('ctsetup', 0, 355, 300, 201))
    row('long', 'longraw', 'longunsmo')
    row('maskroute', 'maskpreview', ('maskaccepted', 0, 0, 300, 260))
    row('gap', 'gappreview', ('gapresult', 0, 495, 300, 298))
    row('routes', 'branches', 'anterior')
    row('list', ('routes', 0, 0, 300, 280))
    row('smoothing', 'before0', 'after0')
    row('bendstrip', ('before1', 117, 51, 178, 378), ('after1', 117, 51, 178, 378))
    row('bendplane', ('before2', 75, 120, 254, 226), ('after2', 75, 120, 254, 226))
    row('frame', 'focalcross', 'focalstrip')
    row('grid', 'obliqueaxial', 'obliquesection40')
    row('trio', 'tortuousstra0', 'tortuousstre0', 'tortuousproj0')
    row('straighten', 'focalaxial', 'focalsection48', 'focalstrip')
    row('strips', 'tortuousraw', 'tortuousstra90')
    row('stretch', 'tortuousstre0', 'tortuousstre90')
    row('field', 'tortuousfield14', 'tortuousfield100')
    row('wide', 'longfield')
    row('projected', 'tortuousproj0', 'tortuousproj90')
    row('overlap', 'overlap0', 'overlap90', 'aortadone')
    row('angle', 'tortuousstre0', 'tortuousangle', ('tortuousrotation', 0, 146, 300, 315))
    row('roll', 'tortuousangle', 'tortuousroll')
    row('ortho', ('aortaortho', 0, 370, 300, 370), 'focalcross')
    row('markers', *((n, 58, 135, 312, 218) for n in ('tortuousstra0', 'tortuousstre0', 'tortuousproj0')))
    row('tilt', 'obliqueaxial', 'obliqueline40')
    row('slabs', *(('depth'+mode, 124, 32, 163, 393) for mode in ('thin','mip','minip','average')))
    row('depth', ('slab', 0, 156, 300, 316))
    row('lines', 'focalline24', 'focalline48')
    row('sheet', 'stripline', 'stripturn')
    row('history', ('aortametric48', 0, 0, 300, 396), 'rolledline')
    row('layer', 'layer', 'maskpreview')
    row('profile', 'focalgraph')
    row('spikes', 'focalgraph', 'aortagraph')
    row('contour', ('contour', 0, 0, 300, 394))
    row('volume', 'frontv', 'sidev')
    row('reopen', 'reopen')
    row('write', ('writtenv', 0, 715, 300, 158))
    row('wave', 'tortuousdone', 'tortuous0')
    row('trunk', 'aorta0', 'aortadone')
    row('aortameasure', 'aortaline24', 'aortaline48', 'aortagraph')
    row('end', ('launchv', 1052, 185, 300, 242), 'frontv')
    row('guide', 'guided', ('append', 0, 68, 300, 363))
    row('handles', 'tortuousfield100')
    row('erase', 'intact', 'erased')
    print(len(sources), 'distinct vascular source captures')


def lung_figures():
    """Compose original viewports and draw two independent quantitative plots."""
    import json
    from PySide6.QtCore import QPoint

    sources = set()

    def row(name, *specs, labels=()):
        args = [(s,) if isinstance(s, str) else s for s in specs]
        sources.update(a[0] for a in args)
        save('l-' + name, *(part(*a) for a in args), labels=labels)

    def centre(name):
        return name, 0, 282, 450, 362

    def panel(name, top=0, height=305):
        return name, 0, top, 300, height

    row('overview', 'Signal-overview', labels=((111, 121), (315, 120), (85, 680),
        (254, 270), (715, 214), (715, 683), (1363, 224), (1210, 853)))
    row('import', ('Signal-import', 0, 0, 1250, 277))
    row('roles', panel('Signal-separate'), panel('Signal-existing'))
    row('reuse', panel('Signal-existing'), panel('Signal-restored', 0, 305))
    row('match', ('Signal-fusion', 0, 328, 925, 338))
    row('review', ('Signal-fusion', 923, 104, 324, 500),
        ('Shift-adjust', 923, 315, 324, 500))
    row('shift', *((s, 8, 320, 300, 360) for s in
        ('Signal-fusion', 'Shift-fusion', 'Shift-adjust')))
    row('linked', ('Points-linked', 185, 73, 909, 990))
    row('point', ('Points-locator', 185, 142, 909, 904))
    row('outline', ('Manual-threshold', 186, 152, 450, 403), panel('Manual-tools', 0, 420))
    row('bad', 'Offset-bad', centre('Repair-inside'))
    row('mask', 'Signal-mask', 'Signal-created')
    row('extent', centre('Signal-unmasked'), centre('Signal-inside'), centre('Crop-inside'))
    row('crop', 'Crop-mask', 'Crop-created')
    row('support', *(centre(s+'-raw20-slice') for s in ('Signal', 'Coarse', 'Partial')))
    row('coverage', *(panel(s+'-raw20-value', 145, 150) for s in ('Signal', 'Coarse', 'Partial')))
    row('cutoff', panel('Signal-raw20-slider', 80, 235), centre('Signal-raw20-flash'))
    row('preview', *(centre('Sweep-raw'+s+'-flash') for s in ('15', '20', '25')))
    row('classes', centre('Signal-raw20-slice'), panel('Signal-raw20-value', 575, 285))
    row('quick', panel('Signal-raw20-value', 140, 157), panel('Signal-clean-value', 140, 157))
    row('sweep', *(centre('Sweep-raw'+s+'-slice') for s in ('10', '20', '30')))
    row('jump', *(panel('Sweep-raw'+s+'-value', 145, 151) for s in ('19p5', '20', '20p5')))
    row('editor', 'Ops-clean-editor', panel('Ops-clean-apply', 0, 337))
    row('library', panel('Signal-clean-apply', 100, 235), panel('Signal-clean-value', 570, 290))
    for name, a, b in [('size', 'erode', 'dilate'), ('shape', 'open', 'close'),
                       ('pieces', 'remove_small', 'keep_largest'), ('gap', 'fill_holes', 'smooth'),
                       ('order', 'oc', 'co')]:
        prefix = 'Tiny-' if name == 'pieces' else 'Ops-'
        row(name, *(centre(prefix+key+'-slice') for key in ('raw20', a, b)))
        row(name+'set', *(('Ops-'+op+'-editor', 0, 392, 520, 228) for op in (a, b)))
    row('steps', *((s, 0, 0, 520, 120) for s in ('Ops-oc-editor', 'Ops-co-editor')))
    row('clean', centre('Signal-raw20-slice'), centre('Signal-clean-slice'))
    row('metrics', panel('Stats-low-settings', 0, 560), panel('Stats-ct-settings', 0, 560))
    for name in ('low', 'high', 'ct', 'processed'):
        row(name, ('Stats-'+name+'-table', 0, 0, 1070, 145))
    row('regions', 'Right-mask', 'Left-mask')
    row('side', *(centre(s+'-raw20-slice') for s in ('Right', 'Left', 'Signal')))
    row('factor', panel('Signal-raw20-slider', 85, 225), panel('Tenfold-raw200-slider', 85, 225))
    row('equivalent', centre('Signal-raw20-slice'), centre('Tenfold-raw200-slice'))
    row('stage', panel('Stage-raw20-value', 145, 155), panel('Stage-remove_small-value', 145, 155))
    row('repeat', 'Stagebefore', 'Stageafter')
    row('surfaces', 'Signalbefore', 'Signalafter')
    row('both', 'Signalafternormal', 'Signalafterboth')
    row('map', 'Signalaftercut', 'Signalafterinner', 'Signalaftermap')
    row('reopen', 'Signal-reopen')
    row('bundle', 'Stats-bundle')
    row('later', centre('Signal-raw20-slice'), centre('Later-raw20-slice'))
    row('follow', centre('Signal-clean-slice'), centre('Later-clean-slice'))
    row('compare', panel('Later-raw20-value', 145, 155), panel('Later-clean-value', 145, 155))
    print(len(sources), 'lung source captures')
    checks = json.loads((folder.parent/'kit/Pulmonary/Checks.json').read_text())
    for key, rows in [('cutoffs', checks['cutoffs']),
                      ('operations', {'Original': checks['cutoffs']['20'],
                                      **checks['operations']})]:
        chart = QImage(1080, 104 + len(rows)*47, QImage.Format.Format_RGB32)
        chart.fill(QColor('#edf5f6'))
        painter = QPainter(chart)
        painter.setFont(QFont('DejaVu Sans', 20, QFont.Weight.Bold))
        painter.setPen(QColor('#123251'))
        painter.drawText(QPoint(28, 48), 'Cutoff' if key == 'cutoffs' else 'Sequence')
        painter.drawText(QPoint(315, 48), 'Defect share of 80,072 classified voxels')
        painter.setFont(QFont('DejaVu Sans', 18))
        names = {'oc': 'Open then close', 'co': 'Close then open', 'clean': 'Cleanup',
                 'remove_small': 'Remove small', 'keep_largest': 'Keep largest'}
        for i, (name, data) in enumerate(rows.items()):
            y = 98 + 47*i
            v = data['percent']
            painter.drawText(28, y, names.get(name, name.replace('_', ' ').capitalize()))
            painter.fillRect(315, y-22, 592, 23, QColor('#dce7ec'))
            painter.fillRect(315, y-22, round(74*v), 23,
                             QColor('#17577a' if name in ('20', 'Original') else '#087d76'))
            painter.drawText(935, y, f'{v:.3f}%')
        painter.end()
        assert chart.save(str(target / ('l-'+key+'.png')))


if '--lungs' in sys.argv[3:]:
    lung_figures()
elif '--vessels' in sys.argv[3:]:
    vessel_figures()
elif '--volume' in sys.argv[3:]:
    volume_figures()
elif '--regions' in sys.argv[3:]:
    segmentation_figures()
elif '--viewer' in sys.argv[3:]:
    viewer_figures()
else:
    first_steps()
