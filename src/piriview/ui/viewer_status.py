"""Persistent cursor readout and small presentation shortcuts in the status bar."""
from dataclasses import replace
from PySide6.QtCore import QObject, QPointF, Qt, QTimer
from PySide6.QtWidgets import QLabel, QToolButton, QSizePolicy
from piriview.app.cursor_values import cursor_sample
from piriview.ui.icons import set_button_icon
from piriview.ui.theme import application_theme


class ViewerStatus(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.pointer = None
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setSingleShot(True)
        self.refresh_timer.timeout.connect(self.refresh)
        self.label = QLabel("Cursor —")
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setMinimumWidth(0)
        self.label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.label.setAccessibleName("Cursor coordinates and source values")
        self.theme_button = QToolButton()
        self.theme_button.setText("Toggle light / dark theme")
        set_button_icon(self.theme_button, "theme", icon_only=True)
        self.theme_button.setToolTip("Toggle light / dark theme; follow System remains available in Preferences")
        self.user_label = QLabel(window.controller.current_user.session_label)
        self.user_label.setTextFormat(Qt.TextFormat.PlainText)
        self.user_label.setAccessibleName("Current workspace identity")
        self.user_label.setToolTip("Projects and newly created segmentations and measurements are attributed to this profile")
        self.logout_button = QToolButton()
        local = window.controller.current_user.device_local
        self.logout_button.setText("Sign in for collaboration" if local else "Sign out")
        set_button_icon(self.logout_button, "user" if local else "logout", icon_only=True)
        self.logout_button.setToolTip("Sign in for collaboration" if local else "Sign out to local workspace")
        bar = window.statusBar()
        bar.addPermanentWidget(self.label, 1)
        bar.addPermanentWidget(self.user_label)
        bar.addPermanentWidget(self.logout_button)
        bar.addPermanentWidget(self.theme_button)
        self.theme_button.clicked.connect(self.toggle_theme)
        self.logout_button.clicked.connect(window.switch_identity)
        for view in window.viewports:
            view.cursor_position_changed.connect(self.moved)
            view.image_label.resized.connect(self.schedule_refresh)
        application_theme().changed.connect(self.refresh)
        self.refresh()

    def set_preferences(self, **changes):
        try:
            current = self.window.controller.user_preferences()
            self.window.controller.set_user_preferences(replace(current, **changes))
        except (ValueError, OSError) as error:
            self.window.statusBar().showMessage(str(error), 6000)
        self.refresh()

    def toggle_theme(self):
        self.set_preferences(theme="light" if application_theme().is_dark else "dark")

    def moved(self, cell_id, position):
        if position is None:
            if self.pointer is not None and self.pointer[0] != cell_id:
                return
            self.pointer = None
        else:
            self.pointer = (cell_id, position)
        self.refresh()

    def schedule_refresh(self):
        # Resolve the pointer after the canvas has adopted a new transform or
        # shape. Coalesce multiple owner events in the same GUI turn.
        self.refresh_timer.start(0)

    def refresh(self):
        show = self.window.controller.user_preferences().cursor_value_overlay
        text, sample, view = "Cursor —", None, None
        for viewport in self.window.viewports:
            if viewport.image_label.cursor_value is not None:
                viewport.image_label.cursor_value = None
                viewport.image_label.update()
        if self.pointer:
            cell_id, position = self.pointer
            view = self.window.viewports[cell_id]
            point = view.image_label.widget_to_image(position-QPointF(view.image_label.pos())) if view.isVisible() else None
            if point is not None:
                try:
                    sample = cursor_sample(self.window.navigation, self.window.imaging, cell_id, *point)
                except (ValueError, IndexError):
                    text = f"Cell {cell_id+1} · cursor value unavailable"
        if sample:
            values = " · ".join(f"{name} {value:.4g} {units}" if value is not None else f"{name} unavailable ({units})"
                                for name, value, units in sample.layers)
            text = f"Cell {sample.cell_id+1} · Row {sample.row+1}, Col {sample.column+1} · {values}"
            if sample.projection:
                values += "\n"+sample.projection
                text += " · "+sample.projection
            if show:
                view.image_label.cursor_value = ((sample.row, sample.column), values)
                view.image_label.update()
        self.label.setText(text)
        detail = text
        if sample and sample.patient_point is not None:
            detail += "\nLPS (mm): "+", ".join(f"{v:.2f}" for v in sample.patient_point)
        self.label.setToolTip(detail)
