"""Discardable live histogram previews through the existing statistics job owner."""
from dataclasses import replace
import math
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QWidget, QFormLayout, QVBoxLayout, QHBoxLayout, QComboBox, QSpinBox, QDoubleSpinBox, QLabel, QPushButton
from piriview.quantification.history import requests_for
from piriview.quantification.runs import HistogramSpec
from piriview.ui.icons import set_button_icon


class HistogramEditor(QWidget):
    def __init__(self, controller, view, committed, parent=None, *, worker=None):
        super().__init__(parent)
        self.controller, self.view, self.committed = controller, view, committed
        self.owner_worker = worker
        self.original = self.preview = None
        self.run_id = None
        self.histogram_key = None
        self._loading = False
        self._bin_dirty = False
        layout = QVBoxLayout(self); form = QFormLayout()
        self.binning = QComboBox(); self.binning.addItems(("Bin count", "Bin width"))
        self.bins = QSpinBox(); self.bins.setRange(1,4096); self.bins.setValue(64)
        self.width = QDoubleSpinBox(); self.width.setDecimals(9); self.width.setRange(1e-9,1e15)
        self.mode = QComboBox()
        for text,key in (("Count","count"),("Fraction","fraction"),("Density","density"),("Cumulative fraction","cumulative")):
            self.mode.addItem(text,key)
        bin_row=QHBoxLayout(); bin_row.addWidget(self.binning); bin_row.addWidget(self.bins); bin_row.addWidget(self.width)
        form.addRow("Bins",bin_row); form.addRow("Vertical axis",self.mode)
        self.low,self.high = QDoubleSpinBox(),QDoubleSpinBox()
        zoom=QHBoxLayout()
        for control,title in ((self.low,"Histogram view minimum"),(self.high,"Histogram view maximum")):
            control.setDecimals(6); control.setRange(-1e100,1e100); control.setAccessibleName(title)
            control.setToolTip("View zoom only; does not remove samples or change exported bins")
            zoom.addWidget(control); control.valueChanged.connect(self.draw)
        self.reset = QPushButton("Fit")
        set_button_icon(self.reset,"reset"); self.reset.setToolTip("Show the full recorded intensity range")
        self.reset.clicked.connect(self.fit); zoom.addWidget(self.reset)
        form.addRow("View range",zoom); layout.addLayout(form)
        buttons=QHBoxLayout()
        self.apply=QPushButton("Apply histogram")
        set_button_icon(self.apply,"check"); self.apply.setToolTip("Save verified bins/display and dependent entropy/uniformity; other measurements are reused")
        self.apply.clicked.connect(self.commit)
        self.discard=QPushButton("Reset preview")
        set_button_icon(self.discard,"reset"); self.discard.setToolTip("Discard uncommitted histogram edits")
        self.discard.clicked.connect(lambda:self.load(self.original,self.histogram_key))
        buttons.addWidget(self.apply); buttons.addWidget(self.discard); layout.addLayout(buttons)
        self.message=QLabel(); self.message.setWordWrap(True); self.message.setTextFormat(Qt.TextFormat.PlainText); layout.addWidget(self.message)
        self.debounce=QTimer(self); self.debounce.setSingleShot(True); self.debounce.setInterval(350); self.debounce.timeout.connect(self.start_preview)
        self.timer=QTimer(self); self.timer.setInterval(75); self.timer.timeout.connect(self.poll)
        for signal in (self.binning.currentIndexChanged,self.bins.valueChanged,self.width.valueChanged):
            signal.connect(self.bins_changed)
        self.mode.currentIndexChanged.connect(self.changed)
        self.load(None,None)

    def stop(self):
        self.debounce.stop()
        if self.run_id:
            self.controller.statistics.cancel(self.run_id)
        self.run_id=None
        # The application's StatisticsWorker (when active) or this drain owns exit.
        if self.controller.statistics.busy:
            self.timer.start()

    def load(self,result,key):
        self.stop(); self._loading=True
        self.original,self.histogram_key,self.preview = result,key,None
        histogram=self.histogram()
        editable = bool(histogram and histogram.status == "ok" and self.controller.statistics.freshness(result.run_id)=="current")
        self.apply.setEnabled(False)
        for control in (self.binning,self.bins,self.width,self.mode,self.discard): control.setEnabled(editable)
        if histogram and histogram.edges:
            self.binning.setCurrentIndex(0)
            self.bins.setValue(len(histogram.counts))
            self.width.setValue((histogram.edges[-1]-histogram.edges[0])/len(histogram.counts))
            self.mode.setCurrentIndex(self.mode.findData(result.spec.histogram.normalization))
            self.fit()
        self.width.hide(); self.bins.show()
        self.message.setText("Changes preview automatically; Apply saves them. Intensity view is zoom only." if editable else
                             "Open unchanged original inputs and calculate a current result to edit this histogram.")
        self._bin_dirty=False
        self._loading=False; self.draw()

    def histogram(self):
        result=self.preview or self.original
        return next((h for h in result.histograms if (h.source_key,h.region_key,h.scope_id)==self.histogram_key),None) if result else None

    def fit(self):
        h=self.histogram()
        if h and h.edges:
            self.low.blockSignals(True); self.high.blockSignals(True)
            self.low.setValue(h.edges[0]); self.high.setValue(h.edges[-1])
            self.low.blockSignals(False); self.high.blockSignals(False)
        self.draw()

    def draw(self):
        h=self.histogram()
        if h:
            self.view.set_result(h,normalization=self.mode.currentData())
            self.view.set_range(self.low.value(),self.high.value())

    def bins_changed(self):
        if not self._loading:
            self._bin_dirty=True
        self.changed()

    def changed(self):
        if self._loading or self.original is None: return
        self.stop(); self.preview=None; self.apply.setEnabled(False)
        self.bins.setVisible(self.binning.currentIndex()==0); self.width.setVisible(self.binning.currentIndex()==1)
        self.draw(); self.message.setText("Updating preview…")
        self.debounce.start()

    def specification(self):
        mode=self.mode.currentData()
        if not self._bin_dirty:
            return replace(self.original.spec.histogram,normalization=mode)
        if len(self.original.spec.sources)>1:
            if self.binning.currentIndex()!=0:
                raise ValueError('Fusion histograms have independent source units. Use bin count; use a single-source run to set a bin width.')
            return HistogramSpec('per_source_equal_width',bin_count=self.bins.value(),normalization=mode)
        if self.binning.currentIndex()==0:
            return HistogramSpec("shared_equal_width" if len(self.original.spec.bindings)>1 else "auto_equal_width",
                                 bin_count=self.bins.value(),normalization=mode)
        histograms=[h for h in self.original.histograms if h.status=="ok"]
        low=min(h.edges[0] for h in histograms); high=max(h.edges[-1] for h in histograms)
        width=self.width.value(); n=math.ceil((high-low)/width)
        if not 1 <= n <= 4096:
            raise ValueError("Choose a width producing 1–4096 bins across the recorded range")
        edges=tuple(low+i*width for i in range(n+1))
        return HistogramSpec("fixed_edges",edges,n,mode)

    def start_preview(self):
        if self.original is None: return
        try:
            spec=self.specification()
            bindings=tuple(replace(b,histogram=spec) for b in requests_for(self.original))
            self.run_id=self.controller.statistics.submit(bindings,self.controller.current_user,
                selection_generation=self.controller.statistics_selection_generation, preview_of=self.original.run_id)
            self.timer.start()
            # Keep owner delivery alive even if this dialog is closed mid-job.
            if self.owner_worker is not None: self.owner_worker.timer.start()
        except (ValueError,KeyError) as error:
            self.message.setText(str(error)); self.apply.setEnabled(False)

    def poll(self):
        service=self.controller.statistics
        service.poll()
        if not self.run_id:
            if not service.busy:self.timer.stop()
            return
        status=service.status(self.run_id)
        if status.state=="succeeded":
            self.preview=service.result(self.run_id)
            self.apply.setEnabled(True)
            self.message.setText("Preview ready. Apply saves it; other measurements are unchanged.")
            self.draw(); self.timer.stop()
        elif status.state in ("failed","cancelled"):
            from .statistics_palette import _reason
            self.message.setText(_reason(status.reason)); self.apply.setEnabled(False); self.timer.stop()

    def commit(self):
        if self.preview is None or not self.run_id:return
        try:
            result=self.controller.statistics.apply_histogram_preview(self.run_id,self.original.run_id,self.controller.current_user)
            self.run_id=None
            self.committed(result)
        except (ValueError,KeyError) as error:
            self.message.setText(str(error)); self.apply.setEnabled(False)
