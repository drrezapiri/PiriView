"""Renderer communication without a display, GPU or Windows installation."""
import json
from pathlib import Path
import tempfile
from unittest.mock import Mock

import pytest

from piriview.three_d import communication as ipc, process
from piriview.three_d.diagnostic import write_report
from piriview.three_d.models import SceneState


def denied(code):
    error = PermissionError("simulated sharing failure")
    error.winerror = code
    return error


@pytest.fixture
def delays(monkeypatch):
    sleeps = []
    monkeypatch.setattr(ipc.time, "sleep", sleeps.append)
    return sleeps


@pytest.mark.parametrize("errors", [[], [5], [32], [33], [5, 32, 5]])
def test_atomic_replace(tmp_path, monkeypatch, delays, errors):
    path = tmp_path / "state.json"
    old = SceneState().to_dict()
    new = SceneState(cut_index=7).to_dict()
    ipc.publish(path, old)
    original = Path.replace
    names = set()

    def replace(src, dest):
        assert dest == path and src.parent == dest.parent and src not in names
        assert ipc.read_message(dest)[0] == old
        assert json.loads(src.read_bytes()) == new
        names.add(src)
        if len(names) <= len(errors):
            raise denied(errors[len(names)-1])
        return original(src, dest)

    monkeypatch.setattr(Path, "replace", replace)
    ipc.publish(path, new)
    assert len(delays) == len(errors) and sum(delays) < .05
    assert ipc.read_message(path)[0] == new
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize("code, attempts", [(5, 4), (32, 4), (112, 1)])
def test_bounded_failure_preserves_previous_and_unowned_files(tmp_path, monkeypatch, delays, code, attempts):
    path = tmp_path / "state.json"
    ipc.publish(path, {"old": True})
    other = tmp_path / "state-other.tmp"
    other.touch()
    replace = Mock(side_effect=denied(code))
    monkeypatch.setattr(Path, "replace", replace)
    with pytest.raises(PermissionError):
        ipc.publish(path, {"old": False})
    assert replace.call_count == attempts
    assert json.loads(path.read_bytes()) == {"old": True}
    assert list(tmp_path.glob("*.tmp")) == [other]


def test_startup_state_failure_does_not_prevent_ready_or_overwrite_newer(tmp_path, monkeypatch, delays):
    timer, warn = Mock(), Mock()
    sender = ipc.StatePublisher(tmp_path, timer, warn)
    tick = timer.timeout.connect.call_args.args[0]
    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", Mock(side_effect=denied(5)))
        sender.update(SceneState())
    warn.assert_called_once()
    timer.start.assert_called_once_with(250)
    write_report(tmp_path, {"status": "ready"})
    for index in range(1, 21):
        sender.update(SceneState(cut_index=index))
    tick()
    assert ipc.read_message(sender.path)[0]["cut_index"] == 20
    assert ipc.read_message(tmp_path / "report.json")[0]["status"] == "ready"


@pytest.mark.parametrize("closing", [True, False])
def test_republish_latest(tmp_path, monkeypatch, closing, delays):
    timer = Mock()
    sender = ipc.StatePublisher(tmp_path, timer, Mock())
    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", Mock(side_effect=denied(32)))
        sender.update(SceneState(cut_index=3))
        sender.update(SceneState(cut_index=4))
    if closing:
        sender.close()
    else:
        timer.timeout.connect.call_args.args[0]()
    assert ipc.read_message(sender.path)[0]["cut_index"] == 4


def test_progress_is_optional_report_is_required(tmp_path, monkeypatch, delays):
    warn = Mock()
    path = tmp_path / "progress.json"
    ipc.publish(path, "Loading")
    monkeypatch.setattr(Path, "replace", Mock(side_effect=denied(5)))
    assert not ipc.publish_optional(path, "Next", warn)
    assert "progress" in warn.call_args.args[0]
    assert ipc.read_message(path)[0] == "Loading"
    with pytest.raises(PermissionError):
        write_report(tmp_path, {"status": "ready"})
    assert not (tmp_path / "report.json").exists()


@pytest.fixture
def renderer():
    runner = process.RendererProcess()
    runner._temporary = tempfile.TemporaryDirectory()
    runner._child = Mock()
    runner._child.poll.return_value = None
    runner._started = process.time.monotonic()
    try:
        yield runner, Path(runner._temporary.name)
    finally:
        runner.stop()


@pytest.mark.parametrize("invalid", [b'{', b'[]', b'{}', b'\xff', b' ' * 65536])
def test_bad_reads_preserve_ready_and_last_state(renderer, invalid):
    runner, output = renderer
    state = SceneState().to_dict()
    ipc.publish(output / "state.json", state)
    write_report(output, {"status": "ready"})
    assert runner.poll().ready
    for name in ("progress", "state", "report"):
        (output / (name + ".json")).write_bytes(invalid)
    for _ in range(4):
        status = runner.poll()
        assert status.ready and status.state == state
    assert "Could not read" in status.message
    write_report(output, {"status": "ready"})
    ipc.publish(output / "state.json", SceneState(cut_index=2).to_dict())
    assert runner.poll().state["cut_index"] == 2


def test_sharing_and_disappearance_at_shutdown(renderer, monkeypatch, delays):
    runner, output = renderer
    write_report(output, {"status": "ready"})
    state = SceneState().to_dict()
    ipc.publish(output / "state.json", state)
    assert runner.poll().state == state
    with monkeypatch.context() as patch:
        patch.setattr(process, "read_message", Mock(side_effect=denied(32)))
        assert runner.poll().ready and not delays
    (output / "state.json").unlink()
    runner._child.poll.return_value = 0
    status = runner.poll()
    assert not status.running and status.state == state and "state" in status.message
    assert not output.exists()


def test_no_false_ready_and_failure_reason_preserved(renderer):
    runner, output = renderer
    ipc.publish(output / "progress.json", "Preparing")
    ipc.publish(output / "state.json", SceneState().to_dict())
    assert not runner.poll().ready
    write_report(output, {"status": "failed", "reason": "Invalid geometry"})
    assert not runner.poll().ready
    (output / "report.json").unlink()
    runner._child.poll.return_value = 1
    assert "Invalid geometry" in runner.poll().message


def test_timeout_still_stops_uninitialized_child(renderer):
    runner, output = renderer
    runner._started -= 61
    child = runner._child
    assert "timed out" in runner.poll().message
    child.terminate.assert_called_once()
    assert not output.exists()
