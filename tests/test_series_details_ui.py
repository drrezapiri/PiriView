import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QMenu

from piriview.ui.collage import CollageLayout
from piriview.ui.main_window import MainWindow
from piriview.ui.series_details import SeriesDetailsDialog, SeriesListWidget
from sync_fixtures import write_sync_pair


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("layout", list(CollageLayout))
def test_right_click_targets_clicked_series_without_assigning_it(app, tmp_path, monkeypatch, layout):
    ids = write_sync_pair(tmp_path)
    window = MainWindow()
    reports = []

    class ChooseDetailsMenu(QMenu):
        def exec(self, position):
            assert self.actions()[0].text() == "Series details…"
            return self.actions()[0]

    def capture_dialog(dialog):
        reports.append(dialog.report_edit.toPlainText())
        dialog.copy_button.click()
        return 0

    monkeypatch.setattr("piriview.ui.series_details.QMenu", ChooseDetailsMenu)
    monkeypatch.setattr(SeriesDetailsDialog, "exec", capture_dialog)
    try:
        window.controller.open_dicom_folder(tmp_path)
        window.controller.assign_series_to_cell(ids[0], cell_id=0)
        window.layout_buttons.setCurrentIndex(window.layout_buttons.findData(layout))
        window.show()
        app.processEvents()
        widget = window.series_list
        items = {widget.item(i).data(Qt.ItemDataRole.UserRole): widget.item(i) for i in range(widget.count())}
        widget.setCurrentItem(items[ids[0]])
        before = window.navigation.snapshot()
        point = widget.visualItemRect(items[ids[1]]).center()
        event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, point, widget.viewport().mapToGlobal(point))
        QApplication.sendEvent(widget.viewport(), event)
        assert len(reports) == 1
        report = reports[0]
        assert report.index("SeriesDescription: Synthetic PT") < report.index("SeriesDescription: Synthetic CT")
        assert "Pixels loaded: False" in report
        assert app.clipboard().text() == report
        assert window.navigation.snapshot() == before
        assert window.imaging.loaded_dataset(ids[1]) is None
        # Existing activation still assigns to the active view after closing details.
        widget.itemActivated.emit(items[ids[1]])
        assert window.navigation.context(0)["dataset_id"] == ids[1]
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def test_empty_space_and_placeholder_have_no_details_action(app, monkeypatch):
    widget = SeriesListWidget()
    widget.addItem("No dataset loaded yet")
    widget.show()
    app.processEvents()

    def forbidden(*args, **kwargs):
        pytest.fail("Empty list area must not open a context menu")

    monkeypatch.setattr("piriview.ui.series_details.QMenu", forbidden)
    try:
        widget.customContextMenuRequested.emit(widget.visualItemRect(widget.item(0)).center())
        widget.customContextMenuRequested.emit(QPoint(5, widget.height() - 10))
    finally:
        widget.close()
        widget.deleteLater()
        app.processEvents()


def test_dialog_is_read_only_copies_exact_report_and_closes(app):
    report = "PiriView — Series details\nA long line: " + "1234567890" * 100 + "\nFinal line\n"
    dialog = SeriesDetailsDialog(report)
    try:
        dialog.show()
        app.processEvents()
        assert dialog.report_edit.isReadOnly()
        assert dialog.report_edit.toPlainText() == report
        dialog.copy_button.click()
        assert app.clipboard().text() == report
        assert dialog.report_edit.horizontalScrollBar().maximum() > 0
        assert dialog.width() <= dialog.screen().availableGeometry().width()
        buttons = dialog.findChild(QDialogButtonBox)
        buttons.button(QDialogButtonBox.StandardButton.Close).click()
        assert not dialog.isVisible()
    finally:
        dialog.deleteLater()
        app.processEvents()
