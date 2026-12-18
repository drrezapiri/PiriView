"""Model Manager and compact AI palette behavior for AI-03."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from piriview.ai.registry import LocalModelRegistry
from piriview.ai.contracts import PortKind
from piriview.ai.workflows import LocalWorkflowRegistry, SelectedInput
from piriview.ui import ai_models
from piriview.ui.ai_models import AIModelManagerDialog, AIModelPalette
from piriview.ui.theme import application_theme

from test_ai_registry import registry, write_package


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_palette_discovers_imports_after_restart_and_explains_run_blockers(
    app, tmp_path
):
    service = registry(tmp_path)
    entry = service.install(write_package(tmp_path / "source"))
    reopened = LocalModelRegistry(service.root.parent)
    palette = AIModelPalette(reopened, "profile-one")
    palette.show()
    app.processEvents()

    assert palette.models.count() == 1
    assert entry.display_name in palette.models.item(0).text()
    assert palette.status_labels["installation"].text() == "Installed"
    assert palette.status_labels["integrity"].text() == "Verified"
    assert palette.status_labels["runtime"].text() == "Unconfigured"
    assert "Not configured" in palette.status_labels["compatibility"].text()
    assert palette.pipeline.topLevelItemCount() == 1
    assert palette.pipeline.topLevelItem(0).childCount() == 5
    assert not palette.run_button.isEnabled()
    assert 'runtime is unavailable' in palette.run_button.toolTip()
    assert palette.advanced.isHidden()
    palette.advanced_toggle.click()

    reopened.set_default("profile-one", entry.install_id)
    app.processEvents()
    assert "Default" in palette.models.item(0).text()
    palette.search.setText("does-not-exist")
    assert palette.models.count() == 0
    assert palette.empty_label.isVisible()
    palette.close()


def test_manager_imports_local_folder_and_manages_registry_state(
    app, tmp_path, monkeypatch
):
    source = write_package(tmp_path / "source")
    service = registry(tmp_path)
    monkeypatch.setattr(
        QFileDialog, "getExistingDirectory", lambda *args, **kwargs: str(source)
    )
    monkeypatch.setattr(
        ai_models,
        "_show_import_preview",
        lambda *args, **kwargs: True,
    )
    monkeypatch.setattr(
        QMessageBox,
        "warning",
        lambda _parent, title, message: pytest.fail(f"{title}: {message}"),
    )
    monkeypatch.setattr(
        ai_models,
        "run_import_task",
        lambda _parent, _message, operation, **_kwargs: operation(),
    )
    dialog = AIModelManagerDialog(service, "profile-one")

    assert dialog.import_button.shortcut().toString() == "Ctrl+I"
    assert dialog.verify_button.shortcut().toString() == "F5"
    dialog.import_folder()
    app.processEvents()

    assert dialog.table.rowCount() == 1
    assert "Generic Research Segmentation" in dialog.details.toPlainText()
    assert "nnunet.v2 API 1" in dialog.details.toPlainText()
    assert "Why Run is unavailable" in dialog.details.toPlainText()
    install_id = service.list_entries()[0].install_id
    dialog.set_default_selected()
    app.processEvents()
    assert (
        service.default_install_id("profile-one", "generic_segmentation") == install_id
    )
    dialog.toggle_selected()
    app.processEvents()
    assert not service.get_entry(install_id).enabled
    assert service.default_install_id("profile-one", "generic_segmentation") is None
    dialog.search.setText("no match")
    assert dialog.table.rowCount() == 0
    dialog.done(0)


def test_manager_lists_workflow_and_palette_checks_selected_image_compatibility(
    app, tmp_path
):
    service = registry(tmp_path)
    service.install(write_package(tmp_path / "source", package_id="generic_segmentation"))
    workflows = LocalWorkflowRegistry(service.root.parent, service)
    payload = {
        "format": "piriview.ai",
        "schema_version": "2.0",
        "kind": "workflow",
        "required_features": [],
        "extensions": {},
        "workflow_id": "generic_segmentation_workflow",
        "revision": 1,
        "parent_revision": None,
        "display_name": "Generic segmentation workflow",
        "inputs": [{
            "name": "image",
            "kind": "image",
            "required": True,
            "spatial_dimensions": 3,
            "channels": [{"name": "CT", "quantity": "ct_attenuation", "unit": "HU"}],
            "geometry": "original_reviewed_grid",
        }],
        "outputs": [{
            "name": "labels",
            "kind": "labelmap",
            "required": True,
            "spatial_dimensions": 3,
            "from": "segment.labels",
        }],
        "nodes": [{
            "node_id": "segment",
            "operation": "model.infer",
            "operation_version": 1,
            "component": {
                "package_id": "generic_segmentation",
                "model_version": "1.0",
                "component_id": "segment",
                "package_sha256": None,
            },
            "parameters": {},
        }],
        "edges": [{"from": "input.image", "to": "segment.image"}],
        "parameters": {},
        "policies": {},
    }
    from piriview.ai.contracts import WorkflowRevision

    workflows.register(WorkflowRevision.from_dict(payload))
    manager = AIModelManagerDialog(
        service, "profile-one", workflow_registry=workflows
    )
    assert manager.workflow_table.rowCount() == 1
    assert "Generic segmentation workflow" in manager.workflow_details.toPlainText()

    palette = AIModelPalette(
        service, "profile-one", workflow_registry=workflows
    )
    palette.set_input_context(SelectedInput(
        "View 1: abdominal CT",
        PortKind.IMAGE,
        3,
        "ct_attenuation",
        "HU",
        True,
    ))
    app.processEvents()
    assert palette.workflow_selector.isEnabled()
    assert "Compatible" in palette.status_labels["compatibility"].text()
    assert 'runtime is unavailable' in palette.run_button.toolTip()
    assert not palette.run_button.isEnabled()
    palette.close()
    manager.done(0)


def test_ai_widgets_follow_light_and_dark_application_palettes(app, tmp_path):
    palette_widget = AIModelPalette(registry(tmp_path), "profile-one")
    manager = application_theme()
    for choice in ("light", "dark"):
        manager.apply(choice)
        app.processEvents()
        colors = palette_widget.palette()
        assert colors.color(QPalette.ColorRole.Text) != colors.color(
            QPalette.ColorRole.Base
        )
        assert palette_widget.manage_button.icon().isNull() is False
    palette_widget.close()


def test_model_preparation_report_does_not_enable_run(app, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QDialog, QPlainTextEdit
    from test_ai_execution_preflight import install_fixture
    service, entry, _ = install_fixture(tmp_path)
    palette_widget = AIModelPalette(service, "profile-one")
    monkeypatch.setattr(ai_models, "run_import_task", lambda _p, _m, operation, **kw: operation())
    reports = []

    def inspect_dialog(dialog):
        reports.append(dialog.findChild(QPlainTextEdit).toPlainText())
        return 0

    monkeypatch.setattr(QDialog, "exec", inspect_dialog)
    for theme in ("light", "dark", "system"):
        application_theme().apply(theme)
        palette_widget.prepare_button.click()
        app.processEvents()
        assert not palette_widget.prepare_button.icon().isNull()
        assert not palette_widget.run_button.isEnabled()
    assert len(reports) == 3
    assert all("Passed — ready for qualification" in r and "not performed" in r for r in reports)
    assert service.get_entry(entry.install_id).runtime.value == "unconfigured"
    palette_widget.close()
