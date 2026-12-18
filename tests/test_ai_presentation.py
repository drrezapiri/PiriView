"""UI-neutral catalogue cards and filters for AI-03."""

from piriview.ai.presentation import AIRegistryPresenter

from test_ai_registry import registry, write_package


def test_presenter_exposes_separate_states_scientific_details_and_pipeline(tmp_path):
    service = registry(tmp_path)
    entry = service.install(write_package(tmp_path / "source"))
    presenter = AIRegistryPresenter(service, "profile-one")
    presenter.set_input_context("View 2: abdominal CT (image, Axial)")

    card = presenter.card(entry.install_id)

    assert card.installation == "Installed"
    assert card.integrity == "Verified"
    assert card.runtime == "Unconfigured"
    assert "Not configured" in card.compatibility
    assert "abdominal CT" in card.compatibility
    assert "experimental" in card.evidence
    assert card.enabled and card.can_enable and card.can_default
    assert not card.is_default
    assert "Configure a workflow" in card.unavailable_reason
    assert "Check AI Engines" in card.unavailable_reason
    assert "qualified model workflow" in card.unavailable_reason
    component = card.components[0]
    assert component.task == "Segmentation"
    assert "image 3D" in component.inputs
    assert "labelmap 3D" in component.outputs
    assert "nnunet.v2 API 1" in component.adapter
    assert "segment.checkpoint" in component.artifacts
    assert "infer: supported" in component.capabilities
    assert "Original folder:" in card.technical_details
    assert "Original folder:" not in card.details
    assert "Intended use:" in card.details


def test_presenter_search_version_state_filters_and_profile_default_survive_restart(
    tmp_path,
):
    service = registry(tmp_path)
    first = service.install(write_package(tmp_path / "v1", b"one", version="1.0"))
    second = service.install(write_package(tmp_path / "v2", b"two", version="2.0"))
    service.set_enabled(first.install_id, False)
    service.set_default("profile-one", second.install_id)

    reopened = registry(tmp_path)
    presenter = AIRegistryPresenter(reopened, "profile-one")

    assert presenter.versions() == ("1.0", "2.0")
    assert len(presenter.cards(search="segmentation")) == 2
    assert [card.version for card in presenter.cards(version="2.0")] == ["2.0"]
    assert [card.install_id for card in presenter.cards(state_filter="enabled")] == [
        second.install_id
    ]
    assert {card.install_id for card in presenter.cards(state_filter="attention")} == {
        first.install_id,
        second.install_id,
    }
    assert presenter.card(second.install_id).is_default


def test_presenter_reports_changed_manifest_without_repeated_registry_events(tmp_path):
    service = registry(tmp_path)
    entry = service.install(write_package(tmp_path / "source"))
    events = []
    service.subscribe(events.append)
    (entry.managed_path / "model.json").write_text("{}", encoding="utf-8")
    presenter = AIRegistryPresenter(service, "profile-one")

    first = presenter.card(entry.install_id)
    second = presenter.card(entry.install_id)

    assert first.integrity == second.integrity == "Changed"
    assert not first.enabled and not first.can_enable
    assert "could not be verified" in first.details
    assert [event.kind for event in events] == ["integrity_changed"]
