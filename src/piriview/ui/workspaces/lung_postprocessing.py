"""Compact package intentions; shared masks, workers and morphology retain ownership."""
from pathlib import Path
from PySide6.QtCore import QStandardPaths,QSignalBlocker
from PySide6.QtWidgets import QWidget,QVBoxLayout,QComboBox,QPushButton,QLabel,QMessageBox
from piriview.segmentation.packages import PackageLibrary
from piriview.segmentation.lung_packages import calculate
from piriview.app import lung_packages
from piriview.ui.package_editor import PackageEditor
from piriview.ui.package_progress import run_package_task
from piriview.ui.icons import set_button_icon


class LungPostprocessing(QWidget):
    def __init__(self,context,results,parent=None):
        super().__init__(parent)
        self.context=context;self.results=results;self.active=False;self.busy=False
        root=Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
        self.library=PackageLibrary(root/'postprocessing-packages.json')
        self.packages=();layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0)
        self.choice=QComboBox();self.choice.setAccessibleName('Postprocessing package')
        self.choice.setMinimumContentsLength(12);self.choice.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        layout.addWidget(self.choice)
        self.edit=QPushButton('New/Edit Package…');set_button_icon(self.edit,'edit');layout.addWidget(self.edit)
        self.delete=QPushButton('Delete Package…');set_button_icon(self.delete,'remove');layout.addWidget(self.delete)
        self.delete.setToolTip('Delete the selected saved package. Existing segmentation results and their provenance are kept.')
        self.delete.clicked.connect(self.delete_package)
        self.apply=QPushButton('Apply Package');set_button_icon(self.apply,'check');layout.addWidget(self.apply)
        self.status=QLabel();self.status.setWordWrap(True);layout.addWidget(self.status)
        self.edit.clicked.connect(self.edit_package);self.apply.clicked.connect(self.apply_package)
        self.choice.currentIndexChanged.connect(self.refresh)
        self.reload()

    def selected_package(self):return next((p for p in self.packages if p.package_id==self.choice.currentData()),None)

    def reload(self,identity=None):
        try:
            self.packages=self.library.load()
            current=identity or self.choice.currentData()
            with QSignalBlocker(self.choice):
                self.choice.clear();self.choice.addItem('Select package…',None)
                for p in self.packages:self.choice.addItem(p.name,p.package_id)
                self.choice.setCurrentIndex(max(0,self.choice.findData(current)))
            self.refresh()
        except (ValueError,OSError,TypeError) as error:
            self.packages=();self.apply.setEnabled(False);self.delete.setEnabled(False)
            self.status.setText(f'Package library unavailable: {error}')

    def refresh(self):
        self.apply.setEnabled(False)
        self.edit.setEnabled(self.active and not self.busy)
        self.choice.setEnabled(self.active and not self.busy)
        self.delete.setEnabled(self.active and not self.busy and self.selected_package() is not None)
        if not self.active or self.busy:return
        try:
            lung_packages.eligible(self.context.controller,self.context.current_lung_fusion(),self.results.selected_id)
            if self.selected_package() is None:raise ValueError('Choose a saved package, or create one.')
            self.apply.setEnabled(True);self.status.setText('Apply creates an independent POST PROCESS result.')
        except (ValueError,KeyError,TypeError) as error:self.status.setText(str(error))

    def edit_package(self):
        if not self.active or self.busy:return
        dialog=PackageEditor(self.library,self.selected_package(),self)
        dialog.exec();saved=dialog.saved;dialog.deleteLater()
        self.reload(saved.package_id if saved else None)

    def delete_package(self):
        if not self.active or self.busy:return
        try:
            package=self.selected_package()
            if package is None:raise ValueError('Select a saved package to delete')
            answer=QMessageBox.question(self,'Delete Package',
                f'Delete saved package “{package.name}”?\n\nExisting segmentation results and their execution provenance will be kept.',
                QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
            if answer!=QMessageBox.StandardButton.Yes:return
            if not self.active or self.busy or self.selected_package()!=package:
                raise ValueError('Package selection changed; review deletion again')
            self.library.delete(package.package_id,expected=package)
            self.reload()
        except (ValueError,OSError,TypeError) as error:
            self.reload();self.status.setText(str(error))

    def apply_package(self):
        if not self.active or self.busy:return
        c=self.context.controller
        try:
            package=self.selected_package()
            if package is None:raise ValueError('Choose a saved package.')
            if package not in self.library.load():raise ValueError('Saved package changed; reopen the package selector.')
            job=lung_packages.capture(c,self.context.current_lung_fusion(),self.results.selected_id,package)
            self.busy=True;self.refresh();self.results.set_busy(True)
            def publish(result):
                if not self.active or self.context.current_lung_fusion()!=job.request.source.fusion_id:
                    raise ValueError('Lung workspace changed; no result published')
                if package not in self.library.load():raise ValueError('Package changed during execution; no result published')
                lung_packages.publish(c,job,result)
            result=run_package_task(self,package.name,lambda cancel,progress:calculate(job.request,cancel,progress),publish)
            self.status.setText(f'Created {result.name}.')
        except Exception as error:self.status.setText(str(error) or 'Cancelled; no result published.')
        finally:
            self.busy=False
            self.results.set_busy(False)
            message=self.status.text();self.refresh();self.status.setText(message)
