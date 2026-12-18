"""Series-list intentions and a read-only, copyable report dialog."""

from piriview.ui.icons import set_button_icon
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QLabel,
                               QListWidget, QListWidgetItem, QMenu, QPlainTextEdit, QPushButton, QVBoxLayout)
from piriview.ui.series_thumbnails import (ThumbnailDelegate, ThumbnailQueue, COUNT_ROLE, PREVIEW_ROLE, MODALITY_ROLE,
    GROUP_ROLE,PARENT_ROLE,SEGMENTATION_ROLE,ANCHOR_ROLE,CAPTION_ROLE,MASKED_ROLE,EXPANDED_ROLE)


class SeriesListWidget(QListWidget):
    remove_requested = Signal(str)
    details_requested = Signal(str)
    fusion_edit_requested = Signal(str)
    calibration_requested = Signal(str)
    masked_export_requested = Signal(str)
    segmentation_requested = Signal(str,str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_context_menu)
        self.setItemDelegate(ThumbnailDelegate(self))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.thumbnails = ThumbnailQueue(self)
        self.thumbnails.ready.connect(self._preview_ready)
        self._expanded=set()
        self._requests={}
        self.currentItemChanged.connect(self._reveal_current)

    def selected_dataset_id(self):
        item=self.currentItem()
        return (item.data(ANCHOR_ROLE) if item.data(SEGMENTATION_ROLE) else item.data(Qt.ItemDataRole.UserRole)) if item else None

    def set_series(self, requests, groups=(), segmentations=()):
        current = self.currentItem()
        selected = current.data(Qt.ItemDataRole.UserRole) if current else None
        scroll = self.verticalScrollBar().value()
        selected_ref=current.data(SEGMENTATION_ROLE) if current else None
        self.blockSignals(True)
        self.clear()
        self._requests={r.descriptor.dataset_id:r for r in requests}
        grouped={g.fusion_id:g for g in groups}
        members={identity for g in groups for identity in (g.base_id,g.overlay_id)}
        masks={m.segmentation_id:m for m in segmentations}
        self._expanded.intersection_update(grouped)
        chosen=None
        def add(request,parent=None,caption=None):
            source = request.descriptor
            number = source.series_number
            text = (f"Series {number}" if number is not None else "Series") + f"\n{source.modality or 'Image'} — {source.description or 'Unnamed series'}\n{source.image_count} slices"
            item = QListWidgetItem(text)
            item.setToolTip(text + "\nDouble-click to display · Right-click for series details")
            item.setData(Qt.ItemDataRole.UserRole, source.dataset_id)
            item.setData(Qt.ItemDataRole.UserRole + 1, source.modality == "FUSION")
            item.setData(COUNT_ROLE, source.image_count)
            item.setData(MODALITY_ROLE, source.modality)
            item.setData(MASKED_ROLE,bool(getattr(request.dataset,'masked_metadata',None)) or source.dataset_id in grouped)
            item.setData(PARENT_ROLE,parent)
            item.setData(CAPTION_ROLE,caption)
            self.addItem(item)
            if parent:item.setHidden(parent not in self._expanded)
            return item
        for request in requests:
            identity=request.descriptor.dataset_id
            if identity in members:continue
            group=grouped.get(identity)
            item=add(request,caption=request.descriptor.description if group else None)
            if group:
                item.setData(GROUP_ROLE,True);item.setData(EXPANDED_ROLE,identity in self._expanded)
                item.setToolTip(item.toolTip()+'\nClick the arrow or press Right/Left to expand/collapse components')
            if identity==selected:chosen=item
            if not group:continue
            for child_id,caption in ((group.base_id,'CT layer'),(group.overlay_id,'Overlay layer')):
                child=self._requests.get(child_id)
                if child is None:continue
                semantics=getattr(child.dataset,'value_semantics',None)
                if child_id==group.overlay_id and semantics and 'iodine' in semantics.quantity.casefold():caption='Iodine layer'
                child_item=add(child,identity,caption)
                if child_id==selected and chosen is None:chosen=child_item
            ref=QListWidgetItem('Copied segmentation')
            ref.setData(SEGMENTATION_ROLE,group.segmentation_id);ref.setData(ANCHOR_ROLE,group.base_id)
            ref.setData(PARENT_ROLE,identity)
            ref.setToolTip((masks[group.segmentation_id].name if group.segmentation_id in masks else 'Copied segmentation unavailable')+
                '\nOpen in the existing Segmentation Palette')
            self.addItem(ref);ref.setHidden(identity not in self._expanded)
            if selected_ref==group.segmentation_id:chosen=ref
        if not requests:
            self.addItem("No series loaded")
        if chosen is not None:
            self.setCurrentItem(chosen)
            parent=chosen.data(PARENT_ROLE)
            if parent:self.set_group_expanded(parent,True,request_previews=False)
        self.blockSignals(False)
        self.verticalScrollBar().setValue(scroll)
        self._request_previews()

    def _request_previews(self):
        ids={self.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.count()) if not self.item(i).isHidden()}
        self.thumbnails.request(tuple(r for identity,r in self._requests.items() if identity in ids))

    def set_group_expanded(self,identity,expanded,*,request_previews=True):
        if expanded:self._expanded.add(identity)
        else:self._expanded.discard(identity)
        selected=self.currentItem()
        parent=None
        for row in range(self.count()):
            item=self.item(row)
            if item.data(GROUP_ROLE) and item.data(Qt.ItemDataRole.UserRole)==identity:
                parent=item;item.setData(EXPANDED_ROLE,expanded)
            if item.data(PARENT_ROLE)==identity:item.setHidden(not expanded)
        if not expanded and selected is not None and selected.data(PARENT_ROLE)==identity and parent:
            self.setCurrentItem(parent)
        if request_previews:self._request_previews()
        self.viewport().update()

    def _reveal_current(self,current,previous):
        if current and current.isHidden() and current.data(PARENT_ROLE):
            self.set_group_expanded(current.data(PARENT_ROLE),True)

    def mousePressEvent(self,event):
        item=self.itemAt(event.position().toPoint())
        if item and item.data(GROUP_ROLE):
            rect=self.visualItemRect(item)
            if rect.left()+8<=event.position().x()<=rect.left()+30 and rect.top()+6<=event.position().y()<=rect.top()+30:
                self.setCurrentItem(item)
                self.set_group_expanded(item.data(Qt.ItemDataRole.UserRole),not item.data(EXPANDED_ROLE))
                event.accept();return
        super().mousePressEvent(event)

    def keyPressEvent(self,event):
        item=self.currentItem()
        if item and item.data(GROUP_ROLE) and event.key() in (Qt.Key.Key_Right,Qt.Key.Key_Left,Qt.Key.Key_Space):
            expanded=event.key()==Qt.Key.Key_Right or (event.key()==Qt.Key.Key_Space and not item.data(EXPANDED_ROLE))
            self.set_group_expanded(item.data(Qt.ItemDataRole.UserRole),expanded);event.accept();return
        if item and item.data(PARENT_ROLE) and event.key()==Qt.Key.Key_Left:
            self.set_group_expanded(item.data(PARENT_ROLE),False);event.accept();return
        super().keyPressEvent(event)

    def _preview_ready(self, dataset_id, preview, error):
        for row in range(self.count()):
            item = self.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == dataset_id:
                item.setData(PREVIEW_ROLE, preview)
                item.setData(Qt.ItemDataRole.UserRole + 5, bool(error))
                if error:
                    item.setToolTip(item.toolTip() + "\n" + error)

    def _show_context_menu(self, position):
        item = self.itemAt(position)
        if item is not None and item.data(SEGMENTATION_ROLE):
            self.segmentation_requested.emit(item.data(SEGMENTATION_ROLE),item.data(ANCHOR_ROLE));return
        dataset_id = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if not dataset_id:
            return
        menu = QMenu(self)
        details = menu.addAction("Series details…")
        edit = menu.addAction("Edit fusion alignment…") if item.data(Qt.ItemDataRole.UserRole + 1) else None
        calibration = menu.addAction("Quantitative calibration…") if edit is None else None
        export = menu.addAction('Export masked result…') if item.data(MASKED_ROLE) else None
        menu.addSeparator()
        remove = menu.addAction("Remove series…")
        selected = menu.exec(self.viewport().mapToGlobal(position))
        if selected == remove:
            self.remove_requested.emit(str(dataset_id))
        elif selected == details:
            self.details_requested.emit(str(dataset_id))
        elif edit is not None and selected == edit:
            self.fusion_edit_requested.emit(str(dataset_id))
        elif calibration is not None and selected == calibration:
            self.calibration_requested.emit(str(dataset_id))
        elif export is not None and selected == export:
            self.masked_export_requested.emit(str(dataset_id))
        menu.deleteLater()


class SeriesDetailsDialog(QDialog):
    def __init__(self, report: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Series details")
        layout = QVBoxLayout(self)
        hint = QLabel("Includes the selected series and series assigned to viewports. "
                      "Copy the report to share the geometry and sync results.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.report_edit = QPlainTextEdit(report)
        self.report_edit.setReadOnly(True)
        self.report_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.report_edit.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        layout.addWidget(self.report_edit)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.copy_button = QPushButton("Copy report")
        set_button_icon(self.copy_button, "copy")
        buttons.addButton(self.copy_button, QDialogButtonBox.ButtonRole.ActionRole)
        self.copy_button.clicked.connect(self._copy_report)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        available = self.screen().availableGeometry()
        self.resize(min(920, int(available.width() * .9)), min(700, int(available.height() * .9)))

    def _copy_report(self):
        QApplication.clipboard().setText(self.report_edit.toPlainText())
