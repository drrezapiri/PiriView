"""GUI-thread delivery and shell lifecycle wiring for Statistics."""
from threading import get_ident
from time import monotonic, sleep
import pytest
pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication
from piriview.quantification.adapters import OwnerInputs
from piriview.quantification.service import StatisticsService
from piriview.ui.statistics_worker import StatisticsWorker
from test_statistics_service import owners, request, USER


def test_gui_owned_timer_delivers_on_application_thread_and_stops():
    app = QApplication.instance() or QApplication([])
    imaging, segmentation, _, _ = owners()
    service = StatisticsService(OwnerInputs(imaging, segmentation))
    service.DEBOUNCE_SECONDS = 0
    worker = StatisticsWorker(service)
    delivered = []
    worker.changed.connect(lambda status: delivered.append((get_ident(), status)))
    run = worker.submit(request(), USER)
    end = monotonic() + 4
    while service.busy:
        app.processEvents()
        assert monotonic() < end
        sleep(.005)
    assert service.status(run).state == "succeeded"
    assert delivered and all(thread == get_ident() for thread, _ in delivered)
    assert not worker.timer.isActive()
    worker.close()


def test_controller_preserves_explicit_selection_on_navigation_and_invalidates_workspace():
    from piriview.app.controller import ViewerController
    from piriview.navigation.service import NavigationService
    from piriview.core.events import ViewerEvent
    imaging, segmentation, _, _ = owners()
    controller = ViewerController(NavigationService(), imaging, segmentation=segmentation, user=USER)
    service = controller.statistics
    run = service.submit(request(), USER)
    controller._emit(ViewerEvent(topic="active_cell_changed", cell_id=0))
    assert service.status(run).state == "queued"
    run = service.submit(request(), USER)
    controller._emit(ViewerEvent(topic="project_loaded"))
    assert service.status(run).state == "cancelled"
    service.close()
