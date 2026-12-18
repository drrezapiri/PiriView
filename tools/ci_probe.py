import json, os, time, sys
from pathlib import Path
import pytest

def emit(data):
    with Path(os.environ.get('CI_PROBE_LOG', 'probe.jsonl')).open('a') as stream:
        stream.write(json.dumps(data) + '\n')

def widgets():
    mod = sys.modules.get('PySide6.QtWidgets')
    app = mod.QApplication.instance() if mod else None
    return list(app.allWidgets()) if app else []

def geometry(w):
    return dict(type=type(w).__name__, name=w.objectName(), size=[w.width(),w.height()],
        hint=[w.minimumSizeHint().width(),w.minimumSizeHint().height()], visible=w.isVisible())

@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(item, nextitem):
    start = time.perf_counter()
    yield
    ws=widgets()
    emit(dict(test=item.nodeid, seconds=time.perf_counter()-start, widgets=len(ws),
        top_levels=[geometry(w) for w in ws if w.parentWidget() is None]))

@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome=yield
    report=outcome.get_result()
    if report.when == 'call':
        details=[]
        w=item.funcargs.get('viewer')
        if w:
            from PySide6.QtWidgets import QAbstractScrollArea, QListWidget, QPushButton
            details=[geometry(w)]
            for child in w.tool_palettes.findChildren(QAbstractScrollArea):
                if not child.isVisible(): continue
                d=geometry(child);d.update(hscroll=child.horizontalScrollBar().maximum(),vscroll=child.verticalScrollBar().maximum())
                if isinstance(child,QListWidget):
                    d.update(count=child.count(), row_height=child.sizeHintForRow(0), viewport_height=child.viewport().height())
                details.append(d)
            details += [dict(geometry(b),text=b.text(),enabled=b.isEnabled()) for b in w.tool_palettes.findChildren(QPushButton) if b.isVisible()]
        emit(dict(case=item.nodeid,outcome=report.outcome,phase=report.when,geometry=details,measurements=dict(report.user_properties)))

def pytest_sessionstart(session):
    from piriview.ui.theme import ThemeManager
    original=ThemeManager.apply
    def apply(self,choice):
        n=len(widgets());changed=self._dark;start=time.perf_counter()
        try:return original(self,choice)
        finally:emit(dict(theme=choice,before=changed,after=self._dark,seconds=time.perf_counter()-start,widgets=n))
    ThemeManager.apply=apply
