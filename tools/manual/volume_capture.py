"""Replay the three Stage and Lab imports into temporary application snapshots."""
import os
from pathlib import Path
import sys
import tempfile
from threading import Event
from unittest.mock import patch

import numpy as np
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QColorDialog

import capture
from capture import shot, settle, window, ImportReviewDialog, ImportRole
from regions import start, select, choose, count
from volume_case import stage
from segmentation_case import laboratory

from piriview.app import lung_perfusion, lung_packages
from piriview.fusion.workspace import FusionWorkspace
from piriview.imaging import masked_volume
from piriview.segmentation import perfusion
from piriview.segmentation.lung_packages import calculate
from piriview.segmentation.packages import ProcessingPackage, PackageStep
from piriview.three_d.package import write_scene, read_scene


def freeze(c, name, item):
    state = c.three_d.default_state(c.imaging, c.segmentation, item.segmentation_id)
    c.configure_three_d(state)
    folder = output/name
    write_scene(folder, c.three_d_scene())
    data = read_scene(folder)
    np.testing.assert_array_equal(data.mask_values, item.values)
    np.testing.assert_array_equal(data.mask_affine, item.affine)
    print(name, data.name, [(s.name, s.minimum, s.maximum) for s in data.heatmap_sources],
          np.unique(item.values, return_counts=True)[1], state.cut_index)


def shells():
    w, c, p, v = start('Gradient', ('Shells',), 50)
    for k, color in enumerate(['#62b9ee', '#ff9150', '#24d8b8', '#ffd669', '#e777bc'], 1):
        select(c, k)
        with patch.object(QColorDialog, 'getColor', return_value=QColor(color)):
            p.color_button.click()
            settle()
    w.tool_palettes.select('3d')
    for visible in (False, True):
        for k in range(1, 6):
            c.segmentation.set_label_visible(c.segmentation.maps()[0].segmentation_id, k, visible)
        c.segment_tools.changed()
        settle()
        shot(w, 'stage' if visible else 'bare')
    shot(w.three_d_controls, 'launcher')
    freeze(c, 'shells', c.segmentation.maps()[0])
    w.close()


def repair():
    w, c, p, v = start()
    select(c, 3)
    freeze(c, 'lab', c.segmentation.maps()[0])
    choose(p.mode_combo, 'postprocess')
    q = p.postprocessing
    choose(q.scope, 'volume')
    for op in ('remove_small', 'fill_holes'):
        choose(q.operation, op)
        q.limit.setValue(60 if op == 'remove_small' else 0)
        q.apply.click()
    assert count(c) == 7790
    freeze(c, 'fixed', c.segmentation.maps()[0])
    p.undo_button.click()
    p.undo_button.click()
    w.close()


def pair():
    w = window()
    c = w.controller
    scan = c.scan_import([Path(n+'.nii.gz') for n in ('Chest', 'Flow', 'Pair')])
    d = ImportReviewDialog(c, scan, w)
    d.resize(1250, 540)
    d.show()
    settle()
    ids = {x.name.split('.')[0]: x.key for x in scan.candidates}
    d.ct_checks[ids['Chest']].click()
    i = next(i for i, a in enumerate(scan.candidates) if a.key == ids['Pair'])
    choose(d.roles[i], ImportRole.SEGMENTATION)
    choose(d.targets[i], ids['Chest'])
    d.reviewed.setChecked(True)
    shot(d, 'pair-import')
    c.commit_import(c.prepare_import(scan, d.choices(), replace_workspace=True))
    d.reject()
    fusion = FusionWorkspace(c.imaging)
    fusion.select_sources(ids['Chest'], ids['Flow'])
    combined = fusion.commit(description='Practice flow', confirmed=True)
    mask = c.segmentation.maps()[0]
    freeze(c, 'chest', mask)
    req = masked_volume.capture(c.imaging, c.segmentation, combined.dataset_id, mask.segmentation_id,
                                (1,), 'Paired lungs', True)
    folder = masked_volume.prepare(req, Path.cwd()/'masked', Event())
    staged = masked_volume.staged_workspace(req, folder)
    masked_volume.publish(c.imaging, c.segmentation, req, staged)
    identity = staged.imaging.series()[-1].dataset_id
    source = lung_perfusion.capture(c, identity)
    raw = perfusion.generate(source, 20., Event())
    lung_perfusion.publish(c, source, raw)
    c.load_fusion_triplet(identity)
    package = ProcessingPackage('practice', 'Cleanup', (PackageStep('remove_small', 'volume', size_limit=60),))
    job = lung_packages.capture(c, identity, raw.segmentation_id, package)
    result = calculate(job.request, Event(), lambda *_: None)
    lung_packages.publish(c, job, result)
    freeze(c, 'rawpair', raw)
    freeze(c, 'postpair', result)
    assert np.array_equal(raw.values > 0, result.values > 0)
    assert np.isnan(read_scene(output/'postpair').image_values).any()
    assert (np.sum(raw.values == 1), np.sum(result.values == 1)) == (19762, 19722)
    w.tool_palettes.select('3d')
    settle()
    shot(w.three_d_controls, 'post-launch')
    w.close()


if __name__ == '__main__':
    app = QApplication([])
    output = Path(sys.argv[1]).resolve()
    capture.output = output/'raw'
    with tempfile.TemporaryDirectory() as work:
        os.chdir(work)
        for name, data in {**stage(), **laboratory()}.items():
            Path(Path(name).name).write_bytes(data)
        shells()
        repair()
        pair()
