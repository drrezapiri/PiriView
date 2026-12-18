"""Compact navigator over existing segmentation identities, outside the accordion."""
from PySide6.QtCore import Qt, QSignalBlocker
from PySide6.QtWidgets import QGroupBox, QVBoxLayout, QListWidget, QListWidgetItem, QPushButton, QLabel, QMessageBox
from piriview.app import lung_results
from piriview.ui.icons import set_button_icon


class LungResults(QGroupBox):
    def __init__(self, context, parent=None):
        super().__init__('Segmentation Results', parent)
        self.context = context
        self.active = False
        self.contextual = True
        self.busy = False
        self.key = None
        self.selected_id = None
        self.force_visible = True
        self.last_selection = None
        self.rows = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        self.list = QListWidget()
        self.list.setAccessibleName('Segmentation Results')
        self.list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setMinimumHeight(60)
        self.list.setMaximumHeight(140)
        layout.addWidget(self.list)
        self.edit = QPushButton('Edit…')
        set_button_icon(self.edit, 'segment')
        self.edit.setAccessibleName('Edit in Segmentation Palette')
        self.edit.setToolTip('Edit in Segmentation Palette. Open the existing palette. Its visibility and editing controls remain authoritative.')
        self.edit.setEnabled(False)
        layout.addWidget(self.edit)
        self.delete = QPushButton('Delete Result…')
        set_button_icon(self.delete,'remove')
        self.delete.setToolTip('Delete the selected independent POST PROCESS segmentation and all its labels. This cannot be undone.')
        self.delete.setEnabled(False)
        self.delete.clicked.connect(self.delete_selected)
        layout.addWidget(self.delete)
        self.message = QLabel('Load masked Fusion volumes to see results.')
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.list.currentItemChanged.connect(self.select)
        self.list.itemClicked.connect(self.select)
        self.edit.clicked.connect(self.edit_selected)

    def refresh(self):
        c = self.context.controller
        identity = self.context.current_lung_fusion() if self.active else None
        key = (c.navigation.presentation_generation, identity)
        if key != self.key:
            self.selected_id = None
            self.last_selection = None
            self.force_visible = True
            self.key = key
        entries = lung_results.results(c, identity) if identity else ()
        valid = {r.segmentation_id for r in entries}
        if self.selected_id not in valid:self.selected_id = None
        # Follow normal publication/palette selection when it identifies a member.
        selected = c.segmentation.selected
        if selected != self.last_selection:
            self.selected_id = selected[0] if selected and selected[0] in valid else None
            self.last_selection = selected
        rows = tuple((r.segmentation_id, c.segmentation.get(r.segmentation_id).name, r.category) for r in entries)
        with QSignalBlocker(self.list):
            # Selection emits synchronously: retain items unless membership/text
            # changed, so an in-flight Qt mouse event never refers to a deleted row.
            if rows != self.rows:
                self.list.clear()
                for result_id, name, category in rows:
                    item = QListWidgetItem(f'{name} · {category}', self.list)
                    item.setData(Qt.ItemDataRole.UserRole, result_id)
                    item.setToolTip(f'{name}\n{category}\n{result_id}')
                self.rows = rows
            current = next((self.list.item(i) for i in range(self.list.count())
                            if self.list.item(i).data(Qt.ItemDataRole.UserRole) == self.selected_id), None)
            self.list.setCurrentItem(current)
        self.edit.setEnabled(self.selected_id is not None and not self.busy)
        self.delete.setEnabled(False)
        self.delete.setToolTip('Select an independent POST PROCESS result to delete. This cannot be undone.')
        if self.active and not self.busy and self.selected_id is not None:
            try:
                lung_results.review_deletion(c,identity,self.selected_id)
                self.delete.setEnabled(True)
            except (ValueError,KeyError) as error:self.delete.setToolTip(str(error))
        self.message.setText('Select a result to display its associated labels.' if entries else
                             'No results for the loaded masked Fusion.')
        if self.active:c.set_segment_display_provider(self.display if self.contextual else None)

    def display(self, target_id):
        if not self.active or not self.contextual:return None
        c = self.context.controller
        identity = self.context.current_lung_fusion()
        if self.key != (c.navigation.presentation_generation, identity):return ()
        return lung_results.display(c, identity, self.selected_id, target_id, force_visible=self.force_visible)

    def select(self, item, previous=None):
        identity = item.data(Qt.ItemDataRole.UserRole) if item else None
        if identity is None:return
        c = self.context.controller
        try:
            c.require_presentation_transition()
            if identity not in {r.segmentation_id for r in lung_results.results(c, self.context.current_lung_fusion())}:
                raise ValueError('This result is no longer associated with the loaded Fusion.')
            mask = c.segmentation.get(identity)
            self.selected_id = identity
            self.force_visible = True
            c.segmentation.select((identity, mask.labels[0].value) if mask.labels else None)
            c.segment_tools.changed()
        except (ValueError, KeyError) as error:
            self.refresh()
            self.message.setText(str(error))

    def edit_selected(self):
        if self.selected_id is None:return
        self.context.show_palette('segment')

    def set_contextual(self,contextual):
        self.contextual=contextual
        self.force_visible=True
        self.refresh()

    def set_busy(self,busy):
        self.busy=busy
        self.refresh()

    def delete_selected(self):
        if not self.active or self.busy:return
        c=self.context.controller
        try:
            fusion_id=self.context.current_lung_fusion()
            review=lung_results.review_deletion(c,fusion_id,self.selected_id)
            answer=QMessageBox.question(self,'Delete Result',
                f'Delete “{review.item.name}” and all its labels?\n\nThis deletion cannot be undone. '
                'Other segmentations and the saved package will be kept.',
                QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
            if answer!=QMessageBox.StandardButton.Yes:return
            if not self.active or self.busy or self.context.current_lung_fusion()!=fusion_id or self.selected_id!=review.item.segmentation_id:
                raise ValueError('Workspace or selection changed; review deletion again')
            lung_results.delete_result(c,review)
            self.refresh()
        except (ValueError,KeyError) as error:
            self.refresh();self.message.setText(str(error))

    def activate(self):
        self.active = True
        self.refresh()

    def deactivate(self, *, notify=True):
        self.active = False
        self.context.controller.set_segment_display_provider(None, notify=notify)
