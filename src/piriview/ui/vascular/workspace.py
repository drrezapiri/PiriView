"""VASC-owned workspace composition; domain state stays with its service."""
from .presenter import VascularPresenter


class VascularWorkspace:
    def create_tools(self, context, parent):
        self.presenter = VascularPresenter(context, parent)
        return self.presenter.panel

    def activate(self):
        self.presenter.accordion.reset()
        self.presenter.active = True
        self.presenter.cpr.set_active(True)
        self.presenter.refresh()

    def deactivate(self):
        if hasattr(self, 'presenter'):
            self.presenter.measurements.deactivate()
            self.presenter.tracking.cancel_session()
            self.presenter.end_drag(cancel=True)
            self.presenter.active = False
            self.presenter.cpr.set_active(False)
            for viewport in self.presenter.context.viewports:
                viewport.image_label.update()

    def shutdown(self):
        if hasattr(self,'presenter'):
            self.presenter.tracking.cancel_session()
            self.presenter.end_drag(cancel=True)
            self.presenter.measurements.contour.worker.stop()
            self.presenter.tracking.worker.stop()
            self.presenter.cpr.shutdown()
