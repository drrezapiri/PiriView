"""Constrained wrapping rows: reproduce the allocation that caused point-control overlap."""
import pytest
from PySide6.QtCore import QPoint,QRect
from PySide6.QtWidgets import QWidget,QVBoxLayout,QToolButton,QLabel,QScrollArea
from PySide6.QtTest import QTest
from piriview.ui.vascular.section import FlowRow
from test_import_ui import app as app


@pytest.mark.parametrize('width',[250,275,300,320,500])
def test_wrapped_row_minimum_bounds_buttons_under_height_pressure(app,width):
    root=QWidget();layout=QVBoxLayout(root)
    row=FlowRow(layout);buttons=[]
    for i in range(9):
        button=QToolButton();button.setText(str(i));button.setFixedSize(32,32)
        row.addWidget(button);buttons.append(button)
    following=QLabel('Control points (9)');layout.addWidget(following)
    root.resize(width,200);root.show()
    try:
        for target in (width,500,250,width,320,250):
            root.resize(target,root.minimumSizeHint().height());QTest.qWait(30);app.processEvents()
            assert row.height()>=row.heightForWidth(row.width())
            for button in buttons:
                assert row.rect().contains(button.geometry())
                rect=QRect(button.mapTo(root,QPoint()),button.size())
                assert not rect.intersects(following.geometry())
    finally:root.close()


def test_scroll_resize_and_visibility_invalidate_row_height(app):
    root=QWidget();layout=QVBoxLayout(root);rows=[]
    for _ in range(4):
        row=FlowRow(layout);rows.append(row)
        for i in range(9):
            b=QToolButton();b.setText(str(i));b.setFixedSize(32,32);row.addWidget(b)
        layout.addWidget(QLabel('Next control'))
    scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setWidget(root);scroll.resize(250,180);scroll.show()
    try:
        for width in (500,250,320,260,500,250):
            for visible in (False,True):
                for row in rows:row.setVisible(visible)
                scroll.resize(width,180);QTest.qWait(30);app.processEvents()
                if visible:
                    assert scroll.verticalScrollBar().maximum()>0
                    for row in rows:
                        assert row.height()>=row.heightForWidth(row.width())
                        scroll.ensureWidgetVisible(row);app.processEvents()
                        assert scroll.viewport().rect().intersects(QRect(row.mapTo(scroll.viewport(),QPoint()),row.size()))
    finally:scroll.close()


@pytest.mark.parametrize('width',[250,275,300,320])
def test_native_cached_single_line_hints_cannot_clip_second_row(app,width):
    from PySide6.QtCore import QSize
    from piriview.ui.vascular.section import ToolSection
    class CachedHintsRow(FlowRow):
        # Native layout caches can retain these wide/hidden one-line hints.
        # Actual wrapping at the assigned width must still be a hard constraint.
        def sizeHint(self):return QSize(324,32)
        def minimumSizeHint(self):return QSize(32,32)
    root=QWidget();layout=QVBoxLayout(root)
    section=ToolSection('Vessel Paths',layout,False)
    row=CachedHintsRow(section.content);buttons=[]
    for i in range(9):
        b=QToolButton();b.setFixedSize(32,32);row.addWidget(b);buttons.append(b)
    following=QToolButton();following.setText('Control points (0)');section.content.addWidget(following)
    root.resize(width,200);root.show()
    try:
        for target in (width,500,250,width):
            section.toggle.setChecked(False);root.resize(target,root.minimumSizeHint().height())
            section.toggle.setChecked(True);QTest.qWait(50);app.processEvents()
            assert row.height()>=row.heightForWidth(row.width())
            for b in buttons:
                assert row.rect().contains(b.geometry())
                assert not QRect(b.mapTo(root,QPoint()),b.size()).intersects(QRect(following.mapTo(root,QPoint()),following.size()))
    finally:root.close()
