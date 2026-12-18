"""Native Qt layout, progress, partial caches and existing navigation integration."""

from dataclasses import replace
from threading import Event

import numpy as np
import pytest
from PySide6.QtCore import QEventLoop, QRect, Qt, QTimer
from PySide6.QtGui import QTextLayout, QTextOption
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QToolTip
from test_import_ui import app as app  # noqa: PLC0414
from test_import_ui import viewer as viewer  # noqa: PLC0414
from test_vasc15f3_ui import graph_scene as graph_scene  # noqa: PLC0414
from test_vascular_tracking_ui import tracking_scene as tracking_scene  # noqa: PLC0414
from test_vascular_views_ui import wait

from piriview.ui.vascular.diameter_graph import DiameterGraph
from piriview.vascular.segmentation_geometry import DiameterProfile


def wrapped_lines(label):
    widths = []
    for paragraph in label.text().splitlines():
        layout = QTextLayout(paragraph, label.font())
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(option)
        layout.beginLayout()
        while True:
            line = layout.createLine()
            if not line.isValid():
                break
            line.setLineWidth(label.width())
            widths.append(line.naturalTextWidth())
        layout.endLayout()
    return widths


def partial_profile(key=("layout",)):
    area = np.full(240, 78.53981633974483)
    diameter = np.full(240, 10.0)
    area[12] = diameter[12] = np.nan
    area[80:] = diameter[80:] = np.nan
    reasons = tuple(
        "Missing cross-section"
        if i == 12
        else "Not calculated: processing budget"
        if i >= 80
        else ""
        for i in range(240)
    )
    return DiameterProfile(
        key,
        tuple(map(float, range(240))),
        tuple(area),
        tuple(diameter),
        reasons,
        60.0,
        80,
        "60 s processing budget reached",
    )


@pytest.mark.parametrize(
    "width,height", [(155, 220), (155, 800), (190, 300), (210, 800)]
)
@pytest.mark.parametrize("state", ["empty", "error", "partial"])
def test_narrow_graph_title_status_axes_ticks_and_footer_never_overlap_data(
    app, tmp_path, width, height, state
):
    graph = DiameterGraph(None, 0)
    graph.resize(width, height)
    profile = partial_profile() if state == "partial" else None
    message = (
        "Diameter profile exceeded the 60 s processing budget; completed stations remain available and uncalculated stations are marked."
        if state == "error"
        else "80/240 calculated · processing budget reached"
        if state == "partial"
        else "Select a compatible segmentation label"
    )
    graph.set_data(profile, message, (0.0, 239.0), ())
    graph.show()
    app.processEvents()
    try:
        plot = graph.plot()
        canvas = graph.canvas.geometry()
        assert graph.title.geometry().bottom() < graph.status.geometry().top()
        assert graph.status.geometry().bottom() < canvas.top()
        assert canvas.bottom() < graph.footer.geometry().top()
        assert canvas.contains(plot.toRect())
        for label in (graph.title, graph.status, graph.footer):
            needed = label.fontMetrics().boundingRect(
                QRect(0, 0, label.width(), 10000),
                Qt.TextFlag.TextWordWrap,
                label.text(),
            )
            assert needed.height() <= label.height() + 1, (
                label.text(),
                needed,
                label.geometry(),
            )
            # QLabel wraps paragraphs automatically; measure rendered lines,
            # not the width of an entire unwrapped paragraph (Windows fonts).
            assert all(width <= label.width() + 2 for width in wrapped_lines(label))
        fm = graph.fontMetrics()
        for value in graph.distance_ticks():
            tick_width = fm.horizontalAdvance(f"{value:.0f}") + 2
            assert plot.left() - tick_width - 4 > canvas.left() + fm.height()
        assert (
            np.min(np.diff([graph.y(t) for t in graph.distance_ticks()]))
            >= fm.height() * 1.4
        )
        assert graph.status.toolTip() == message
        QTest.mouseMove(graph, graph.footer.geometry().center())
        QTest.mouseMove(graph, graph.status.geometry().center())
        app.processEvents()
        assert QToolTip.text() == message
        QToolTip.hideText()
        if state == "partial":
            assert "uncalculated" in graph.footer.text() and graph.profile.partial
            image = graph.grab().toImage()
            raw = (
                np.frombuffer(image.constBits(), np.uint8)
                .reshape(image.height(), image.bytesPerLine())[:, : image.width() * 4]
                .reshape(image.height(), image.width(), 4)
            )
            assert np.count_nonzero((raw[:, :, 1] > 170) & (raw[:, :, 2] < 160)) > 20, (
                "Completed diameter curve must remain rendered"
            )
        graph.grab().save(str(tmp_path / f"profile-{state}-{width}-{height}.png"))
    finally:
        graph.close()
        graph.deleteLater()
        app.processEvents()


def test_status_line_bound_uses_actual_label_font_after_stylesheet_polishing(app):
    graph = DiameterGraph(None, 0)
    font = graph.font()
    font.setPixelSize(12)
    graph.setFont(font)
    graph.setStyleSheet("QLabel { font-size: 20px; }")
    graph.resize(155, 800)
    graph.show()
    app.processEvents()
    message = "The processing budget was reached; completed stations remain available and uncalculated stations are identified."
    try:
        graph.set_data(partial_profile(), message, (0.0, 239.0), ())
        app.processEvents()
        assert graph.status.fontMetrics().height() > graph.fontMetrics().height()
        assert len(wrapped_lines(graph.status)) <= 3
        assert graph.status.geometry().bottom() < graph.canvas.geometry().top()
        assert graph.status.toolTip() == message
    finally:
        graph.close()
        graph.deleteLater()
        app.processEvents()


def test_worker_progress_and_partial_result_keep_cache_and_navigation_responsive(
    graph_scene, app, monkeypatch
):
    _w, ui, cpr, _path, _mask = graph_scene
    d = cpr.diameters
    entered = Event()
    release = Event()
    calls = []
    compute = d.worker.compute

    def staged(binding, request, cancel, progress):
        calls.append(request[1])
        progress("Calculating sections: 3/22 · 0.1 s")
        entered.set()
        while not release.wait(0.005):
            if cancel.is_set():
                raise ValueError("Calculation cancelled")
        full = compute(binding, request, cancel, progress)
        areas = (*full.area_mm2[:3], *(float("nan") for _ in full.area_mm2[3:]))
        diameters = (
            *full.diameter_mm[:3],
            *(float("nan") for _ in full.diameter_mm[3:]),
        )
        reasons = (
            *full.reasons[:3],
            *("Not calculated: test budget" for _ in full.reasons[3:]),
        )
        return replace(
            full,
            area_mm2=areas,
            diameter_mm=diameters,
            reasons=reasons,
            processed_count=3,
            stop_reason="Test budget reached",
        )

    monkeypatch.setattr(d.worker, "compute", staged)
    ticks = []
    timer = QTimer()
    timer.setInterval(5)
    timer.timeout.connect(lambda: ticks.append(1))
    timer.start()
    d.buttons[0].click()
    wait(app, entered.is_set)
    wait(app, lambda: "3/22" in d.graphs[0].status.text())
    assert d.graphs[0].profile is None and d.running is not None
    cpr.change(0, zoom=1.5, pan=(0, 0.1))
    cpr.move_saved(ui.service.orthogonal().view_id, 5.0)
    wait(app, lambda: len(ticks) >= 3)
    assert len(calls) == 1
    release.set()
    wait(app, lambda: d.graphs[0].profile is not None)
    profile = d.graphs[0].profile
    assert profile.partial and profile.completed_stations == 3 and not d.failed
    assert "uncalculated" in d.graphs[0].footer.text()
    d.buttons[2].click()
    app.processEvents()
    assert d.graphs[2].profile is profile and len(calls) == 1
    d.buttons[0].click()
    d.buttons[0].click()
    app.processEvents()
    assert d.graphs[0].profile is profile and len(calls) == 1
    timer.stop()


def test_hiding_graph_cancels_progress_and_late_result_cannot_be_cached(
    graph_scene, app, monkeypatch
):
    _w, _ui, cpr, _path, _mask = graph_scene
    d = cpr.diameters
    entered = Event()
    cancelled = Event()

    def staged(binding, request, cancel, progress):
        progress("Calculating sections: 1/22")
        entered.set()
        cancel.wait(5)
        cancelled.set()
        return replace(partial_profile(request[1]), processed_count=1)

    monkeypatch.setattr(d.worker, "compute", staged)
    d.buttons[0].click()
    wait(app, entered.is_set)
    d.buttons[0].click()
    wait(app, cancelled.is_set)
    wait(app, lambda: d.worker.current is None)
    assert not d.inputs and not d.cache and not d.progress
    assert not d.graphs[0].isVisible()


def test_real_segmentation_palette_preview_does_not_recalculate_but_commit_invalidates(
    graph_scene, app, monkeypatch
):
    from test_phase6_ui import pixel_position

    w, _ui, cpr, _path, _mask = graph_scene
    c = w.controller
    d = cpr.diameters
    entered = Event()
    cancelled = Event()
    release = Event()
    calls = []
    original = d.worker.compute

    def staged(binding, request, cancel, progress):
        calls.append(request[1])
        if len(calls) == 1:
            entered.set()
            while not release.wait(0.005):
                if cancel.is_set():
                    cancelled.set()
                    raise ValueError("Calculation cancelled")
        return original(binding, request, cancel, progress)

    monkeypatch.setattr(d.worker, "compute", staged)
    d.buttons[0].click()
    wait(app, entered.is_set)
    c.select_cell(1)
    w.tool_palettes.select("segment")
    app.processEvents()
    before = dict(cpr.results)
    panel = w.segment_controls
    panel.diameter.setValue(2.0)
    panel.eraser_button.click()
    target = c.segment_tools.target(1)
    point = (np.array(target.shape) - 1) / 2
    local = pixel_position(w.viewports[1], *point)
    QTest.mousePress(w.viewports[1], Qt.MouseButton.LeftButton, pos=local)
    assert c.segmentation.stroke is not None and c.segmentation.stroke.touched
    assert len(calls) == 1 and not cancelled.is_set(), (
        "Brush preview must not restart a profile"
    )
    QTest.mouseRelease(w.viewports[1], Qt.MouseButton.LeftButton, pos=local)
    wait(app, cancelled.is_set)
    release.set()
    wait(app, lambda: d.graphs[0].profile is not None)
    assert len(calls) == 2 and not d.graphs[0].profile.partial
    assert all(cpr.results[k] is value for k, value in before.items()), (
        "Mask-only updates must not reconstruct CT"
    )


def test_real_clinical_sized_profile_runs_off_qt_thread_during_cpr_navigation(
    graph_scene, app, monkeypatch
):
    from threading import get_ident
    from time import monotonic

    from profile_phantoms import clinical_phantom

    from piriview.vascular.segmentation_geometry import calculate_profile

    _w, ui, cpr, _path, _mask = graph_scene
    binding, long_path = clinical_phantom()
    d = cpr.diameters
    qt_thread = get_ident()
    entered = Event()
    threads = []

    def calculate(_binding, request, cancel, progress):
        threads.append(get_ident())
        entered.set()
        return calculate_profile(binding, (long_path, request[1]), cancel, progress)

    monkeypatch.setattr(d.worker, "compute", calculate)
    ticks = []
    timer = QTimer()
    timer.setInterval(10)
    timer.timeout.connect(lambda: ticks.append(monotonic()))
    timer.start()
    try:
        d.buttons[0].click()
        wait(app, entered.is_set)
        assert d.graphs[0].profile is None
        cpr.change(0, zoom=1.5, pan=(0, 0.1))
        cpr.move_saved(ui.service.orthogonal().view_id, 5.0)
        # Run the actual Qt event loop. Repeated QTest.qWait can retain the
        # Python GIL and starve this many-station Python/NumPy worker, unlike
        # QApplication.exec used by the application.
        loop = QEventLoop()
        poll = QTimer()
        deadline = QTimer()
        deadline.setSingleShot(True)
        deadline.timeout.connect(loop.quit)
        poll.setInterval(25)
        poll.timeout.connect(
            lambda: loop.quit() if d.graphs[0].profile is not None or d.failed else None
        )
        poll.start()
        deadline.start(70000)
        loop.exec()
        poll.stop()
        deadline.stop()
        assert d.graphs[0].profile is not None, d.failed
        result = d.graphs[0].profile
        assert result.completed_stations == 240 and not result.partial
        assert len(threads) == 1 and threads[0] != qt_thread
        assert len(ticks) >= 10
        assert max(np.diff(ticks)) < 1.0, "Profile work blocked the Qt event loop"
    finally:
        timer.stop()
