"""Real subprocess failure/shutdown without starting graphics in pytest's process."""
import os
import subprocess
import sys
import time
from pathlib import Path

from piriview.three_d.process import RendererProcess


def wait_until_done(runner):
    deadline = time.monotonic() + 10
    while runner.poll().running and time.monotonic() < deadline:
        time.sleep(.02)
    assert not runner.poll().running
    return runner.poll()


def test_child_failure_releases_resources_and_allows_restart(monkeypatch):
    real_popen = subprocess.Popen
    outputs = []
    def fail(command, **kwargs):
        outputs.append(Path(command[-1]))
        return real_popen([sys.executable, '-c', 'import os; os._exit(17)'], **kwargs)
    monkeypatch.setattr(subprocess, 'Popen', fail)
    runner = RendererProcess()
    try:
        for _ in range(2):
            runner.start()
            status = wait_until_done(runner)
            assert '17' in status.message and not status.ready
            assert runner.pid is None
            assert not outputs[-1].exists()
    finally:
        runner.stop()


def test_stop_terminates_only_owned_child_and_cleans_temp_directory(monkeypatch):
    real_popen = subprocess.Popen
    launched = []
    def launch(command, **kwargs):
        p = real_popen([sys.executable, '-c', 'import time; time.sleep(30)'], **kwargs)
        launched.append((p, Path(command[-1])))
        return p
    monkeypatch.setattr(subprocess, 'Popen', launch)
    runner = RendererProcess()
    try:
        runner.start(); pid = runner.pid
        runner.start()
        assert runner.pid == pid and len(launched) == 1
        runner.stop()
        assert launched[0][0].poll() is not None
        assert not launched[0][1].exists()
        assert not runner.poll().running
    finally:
        runner.stop()


def test_launch_failure_is_actionable_and_has_no_child(monkeypatch):
    def failure(*args, **kwargs):
        raise OSError('test executable unavailable')
    monkeypatch.setattr(subprocess, 'Popen', failure)
    runner = RendererProcess()
    assert 'executable unavailable' in runner.start().message
    assert runner.pid is None


def test_importing_main_window_does_not_import_vtk():
    result = subprocess.run([sys.executable, '-c',
        'import sys; from piriview.ui.main_window import MainWindow; '
        'assert not any(k == "vtk" or k.startswith("vtkmodules") for k in sys.modules)'],
        capture_output=True, timeout=30, env={**os.environ, 'QT_QPA_PLATFORM': 'offscreen'})
    assert result.returncode == 0, result.stderr.decode(errors='replace')
