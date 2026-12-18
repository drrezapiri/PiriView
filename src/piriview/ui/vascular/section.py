"""Session-local collapsible vascular tools; expansion never edits project state."""
from PySide6.QtCore import Qt, QEvent, QSize, QObject
from PySide6.QtWidgets import QWidget,QVBoxLayout,QToolButton,QSizePolicy,QLayout,QGroupBox
from piriview.ui.icons import set_button_icon


class ToolAccordion(QObject):
    """Exclusive, transient main sections; reset only on real presentation transitions."""
    def __init__(self,panel,sections,*,default_section=None,reset_on_show=True):
        super().__init__(panel)
        self.sections=tuple(sections)
        self.default_section=default_section
        for section in self.sections:
            section.toggle.toggled.connect(lambda opened,s=section:self.opened(s,opened))
        if reset_on_show:panel.installEventFilter(self)
        self.reset()

    def opened(self,section,opened):
        if opened:
            for other in self.sections:
                if other is not section:other.toggle.setChecked(False)

    def reset(self):
        for section in self.sections:section.toggle.setChecked(False)
        if self.default_section is not None:self.default_section.toggle.setChecked(True)

    def eventFilter(self,watched,event):
        if event.type()==QEvent.Type.Show:self.reset()
        return False


class FlowRow(QWidget):
    """Own and bound one wrapping action row, including its width-dependent minimum.

    A bare child FlowLayout advertises a one-line minimum to QVBoxLayout. When
    constrained, it still places wrapped children outside that allocation, into
    the following control. A row widget supplies the actual wrapped minimum and
    owns/clips its buttons; parent layouts negotiate rows as complete widgets.
    No sidebar-wide height patch or arbitrary fixed row height is required.
    """
    def __init__(self,parent_layout,spacing=4):
        super().__init__()
        from piriview.ui.flow_layout import FlowLayout
        self.flow=FlowLayout(self,spacing=spacing)
        policy=QSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Fixed)
        policy.setHeightForWidth(True);self.setSizePolicy(policy)
        parent_layout.addWidget(self)

    def addWidget(self,widget):
        self.flow.addWidget(widget)
        self._sync_height()

    def heightForWidth(self,width):
        return self.flow.heightForWidth(width)

    def minimumSizeHint(self):
        return QSize(self.flow.minimumSize().width(),self.heightForWidth(self.width()))

    def sizeHint(self):
        return QSize(self.flow.sizeHint().width(),self.heightForWidth(self.width()))

    def _sync_height(self):
        # Enforce the measured wrap allocation, not merely a hint. Native parent
        # layout caches can retain the one-line hint from a wider/hidden state.
        # The same flow algorithm supplies this bound and positions the buttons.
        height=self.heightForWidth(self.width())
        if self.minimumHeight()!=height or self.maximumHeight()!=height:
            self.setFixedHeight(height)
            self.updateGeometry()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self._sync_height()

    def showEvent(self,event):
        super().showEvent(event)
        self._sync_height()

    def event(self,event):
        result=super().event(event)
        if event.type()==QEvent.Type.LayoutRequest:self._sync_height()
        return result


class ToolSection(QWidget):
    def __init__(self,title,parent_layout,expanded=True):
        super().__init__()
        # Infer hierarchy from the real layout owner. Only this vascular-local
        # component changes; nested headers and their controls share one inset.
        owner=parent_layout.parentWidget()
        self.nesting_depth=0
        while owner is not None:
            if isinstance(owner,ToolSection):
                self.nesting_depth=owner.nesting_depth+1
                break
            owner=owner.parentWidget()
        layout=QVBoxLayout(self);layout.setContentsMargins(18 if self.nesting_depth else 0,0,0,0);layout.setSpacing(2);layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.toggle=QToolButton();self.toggle.setText(title);self.toggle.setCheckable(True)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        # Maximum caps the section at its wide, unwrapped sizeHint, even
        # when heightForWidth requires taller labels/rows in a narrow sidebar.
        self.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Minimum)
        self.toggle.setObjectName('vascularSectionHeader');self.toggle.setAutoRaise(True)
        weight=400 if self.nesting_depth else 600
        self.toggle.setStyleSheet('QToolButton#vascularSectionHeader { border: none; background: transparent; padding: 2px 0px; text-align: left; font-weight: '+str(weight)+'; color: palette(window-text); }')
        self.toggle.setChecked(expanded);self.toggle.setAccessibleName(title)
        layout.addWidget(self.toggle)
        self.body=QWidget();self.content=QVBoxLayout(self.body)
        self.content.setContentsMargins(0,0,0,0);self.content.setSpacing(3);self.content.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.content.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        layout.addWidget(self.body);parent_layout.addWidget(self)
        self.toggle.toggled.connect(self.expand);self.expand(expanded)

    def expand(self,expanded):
        self.body.setVisible(expanded)
        self.content.invalidate();self.content.activate()
        current=self
        while current is not None:
            layout=current.layout()
            if layout is not None:layout.invalidate();layout.activate()
            current.updateGeometry()
            if isinstance(current,QGroupBox):break  # Existing palette/scroll owner.
            current=current.parentWidget()
        set_button_icon(self.toggle,'down' if expanded else 'right')
        self.toggle.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)

    def event(self,event):
        result=super().event(event)
        if (hasattr(self,'body') and event.type() in
                (QEvent.Type.LayoutRequest,QEvent.Type.Resize,QEvent.Type.Show)):
            # Nested sections must propagate wrapped child minima to their
            # parent. Native layout caches can otherwise reserve the previous
            # (wide or collapsed) height through a theme/width transition.
            layout=self.layout()
            height=max(layout.totalMinimumSize().height(),layout.totalHeightForWidth(self.width()))
            if self.minimumHeight()!=height:
                self.setMinimumHeight(height);self.updateGeometry()
        return result
