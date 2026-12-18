"""Synthetic click-to-paint and in-flight cancellation through the application's Qt worker."""
from time import perf_counter

import numpy as np
import pytest
from PySide6.QtCore import QObject, QEvent, QTimer
from PySide6.QtTest import QTest

from piriview.ui.background import _EffectProgress
from test_file_import import open_images, write_nifti
from test_project_ui import app, viewer
from test_smart_seed_ui import click_seed, configure


@pytest.mark.parametrize('cancel', [False, True])
def test_connected_preview_on_original_grid(app, viewer, tmp_path, cancel):
    w = viewer
    controller = w.controller
    path = write_nifti(tmp_path/'synthetic.nii', np.full((96, 96, 64), 50, dtype=np.int16))
    desc = open_images(controller, [path]).descriptors[0]
    controller.assign_series_to_cell(desc.dataset_id, cell_id=2)
    controller.select_cell(2)
    w._toggle_cell_maximized(2)
    w.tool_palettes.select('segment')
    controller.segment_tools.new(2, 'Synthetic target')
    p = configure(w, auto=False, compact=False)
    p.threshold_minimum.setValue(40)
    p.threshold_maximum.setValue(60)
    p.grow_volume.setValue(100)
    app.processEvents()
    owner = controller.segmentation
    original = owner.label()[0].values
    previous_history = len(owner._undo)
    ticks, paints, cancellations = [], [], []

    class Probe(QObject):
        def eventFilter(self, widget, event):
            if event.type() == QEvent.Type.Paint and p.smart_accept.isEnabled():
                paints.append(perf_counter())
            return False

    canvas = w.viewports[2].image_label
    probe = Probe(canvas)
    canvas.installEventFilter(probe)
    timer = QTimer(w)
    def heartbeat():
        progress = w.findChild(_EffectProgress)
        if progress is not None and progress.isVisible():
            ticks.append(perf_counter())
            if cancel and not cancellations and len(ticks) >= 2:
                cancellations.append(perf_counter())
                progress.cancel_button.click()
    timer.timeout.connect(heartbeat)
    timer.start(10)
    start = perf_counter()
    try:
        click_seed(w)
        returned = perf_counter()
        assert ticks
        assert original is owner.label()[0].values and not original.any()
        assert len(owner._undo) == previous_history
        if cancel:
            assert cancellations and owner.stroke is None and not p.smart_accept.isEnabled()
            assert 'cancelled' in p.effect_summary.text().lower()
            print(f'Cancel click to return: {1000*(returned-cancellations[0]):.1f} ms')
        else:
            deadline = perf_counter() + 5
            while not paints and perf_counter() < deadline:
                QTest.qWait(10)
            assert paints, p.effect_summary.text()
            assert np.count_nonzero(owner.display_map(owner.label()[0]).values) == 100000
            gaps = np.diff([start, *ticks, returned])
            print(f'Click to preview paint: {paints[0]-start:.3f} s; '
                  f'largest heartbeat gap including dialog entry/exit: {1000*max(gaps):.1f} ms')
            p.smart_accept.click()
            assert len(owner._undo) == previous_history+1
            p.undo_button.click()
            np.testing.assert_array_equal(owner.label()[0].values, original)
    finally:
        timer.stop()
        canvas.removeEventFilter(probe)
