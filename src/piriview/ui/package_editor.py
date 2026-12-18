"""Reusable package editor; reuses shared postprocessing parameter controls."""
from uuid import uuid4
from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QLineEdit,QListWidget,QPushButton,QDialogButtonBox,QLabel,QComboBox
from piriview.segmentation.packages import PackageStep,ProcessingPackage
from piriview.segmentation.postprocessing import OPERATIONS
from piriview.ui.segment_postprocessing import PostprocessControls
from piriview.ui.icons import set_button_icon


class PackageEditor(QDialog):
    def __init__(self,library,package=None,parent=None):
        super().__init__(parent)
        self.setWindowTitle('Postprocessing Package Editor')
        self.library=library;self.original=package;self.saved=None;self.row=-1
        self.steps=list(package.steps) if package else []
        self.package_id=package.package_id if package else uuid4().hex
        layout=QVBoxLayout(self)
        self.name=QLineEdit(package.name if package else '')
        self.name.setPlaceholderText('Package name');self.name.setAccessibleName('Package name')
        layout.addWidget(self.name)
        self.list=QListWidget();self.list.setAccessibleName('Ordered processing steps');layout.addWidget(self.list)
        adding=QHBoxLayout();layout.addLayout(adding)
        self.new_operation=QComboBox();self.new_operation.setAccessibleName('Operation to add')
        self.new_operation.addItem('Choose operation…',None)
        for operation,title in OPERATIONS.items():self.new_operation.addItem(title,operation)
        adding.addWidget(self.new_operation,1)
        self.add=QPushButton('Add Step');set_button_icon(self.add,'add')
        self.add.setToolTip('Add the chosen operation to the end of this package.')
        self.add.clicked.connect(self.add_step);adding.addWidget(self.add)
        actions=QHBoxLayout();layout.addLayout(actions)
        for attr,title,icon,fn in (('new','New package','add',self.new_package),
                ('remove','Remove','remove',self.remove_step),('up','Up','up',lambda:self.move(-1)),('down','Down','down',lambda:self.move(1))):
            button=QPushButton(title);set_button_icon(button,icon);button.clicked.connect(fn);actions.addWidget(button);setattr(self,attr,button)
        self.controls=PostprocessControls();self.controls.apply.hide();self.controls.summary.hide();layout.addWidget(self.controls)
        self.controls.operation.currentIndexChanged.connect(self.operation_changed)
        self.status=QLabel();self.status.setWordWrap(True);layout.addWidget(self.status)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.save);buttons.rejected.connect(self.reject);layout.addWidget(buttons)
        self.list.currentRowChanged.connect(self.select_step)
        self.rebuild(0)
        self.resize(520,620)

    def read_step(self):
        p=self.controls
        return PackageStep(p.operation.currentData(),p.scope.currentData(),p.orientation.currentData(),p.radius.value(),p.limit.value())

    def store_step(self):
        if 0<=self.row<len(self.steps):
            self.steps[self.row]=self.read_step()
            step=self.steps[self.row]
            self.list.item(self.row).setText(f'{self.row+1}. {OPERATIONS[step.operation]} · '+self.controls.scope.currentText())

    def rebuild(self,row):
        with QSignalBlocker(self.list):
            self.list.clear()
            for i,s in enumerate(self.steps):self.list.addItem(f'{i+1}. {OPERATIONS[s.operation]} · '+self.controls.scope.itemText(self.controls.scope.findData(s.scope)))
            self.list.setCurrentRow(row if self.steps else -1)
        self.row=-1;self.select_step(self.list.currentRow())

    def select_step(self,row):
        try:self.store_step()
        except ValueError as error:
            self.status.setText(str(error))
            with QSignalBlocker(self.list):self.list.setCurrentRow(self.row)
            return
        self.row=row;self.controls.setEnabled(0<=row<len(self.steps))
        if not 0<=row<len(self.steps):return
        s=self.steps[row];p=self.controls
        p.operation.setCurrentIndex(p.operation.findData(s.operation));p.scope.setCurrentIndex(p.scope.findData(s.scope))
        p.orientation.setCurrentIndex(p.orientation.findData(s.orientation));p.radius.setValue(s.radius_mm);p.limit.setValue(s.size_limit)
        p.refresh()

    def mutate(self,operation):
        try:
            self.store_step();row=operation();self.rebuild(row);self.status.clear()
        except ValueError as error:self.status.setText(str(error))

    def add_step(self):
        operation=self.new_operation.currentData()
        if operation is None:
            self.status.setText('Choose an operation to add.');self.new_operation.setFocus();return
        def add():
            self.steps.append(PackageStep(operation,size_limit=1. if operation=='remove_small' else 0.))
            return len(self.steps)-1
        self.mutate(add)

    def operation_changed(self):
        # Remove Small Islands alone requires a positive limit. Other parameters
        # remain editable through the shared validated postprocessing controls.
        if self.controls.operation.currentData()=='remove_small' and self.controls.limit.value()==0:
            self.controls.limit.setValue(1.)

    def remove_step(self):
        def remove():
            if self.row>=0:self.steps.pop(self.row)
            return min(self.row,len(self.steps)-1)
        self.mutate(remove)

    def move(self,delta):
        def move():
            row=self.row;target=row+delta
            if row>=0 and 0<=target<len(self.steps):self.steps[row],self.steps[target]=self.steps[target],self.steps[row];return target
            return row
        self.mutate(move)

    def new_package(self):
        self.original=None;self.package_id=uuid4().hex;self.name.clear();self.steps=[];self.row=-1;self.rebuild(-1)
        self.new_operation.setCurrentIndex(0)

    def save(self):
        try:
            self.store_step()
            package=ProcessingPackage(self.package_id,self.name.text().strip(),tuple(self.steps))
            self.library.save(package,expected=self.original)
            self.saved=package;self.accept()
        except (ValueError,OSError,TypeError) as error:self.status.setText(str(error))
