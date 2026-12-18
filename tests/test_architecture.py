from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "piriview"


def test_legacy_navigation_authorities_do_not_leak_into_new_package():
    forbidden = (
        "active_collage_index",
        "current_slice",
        "current_orientation",
        "current_raw_image",
        "current_series_index",
    )
    text = "\n".join(
        path.read_text(encoding="utf-8")
        for path in SRC.rglob("*.py")
    )
    for name in forbidden:
        assert name not in text, name


def test_core_and_services_do_not_import_ui():
    for folder in (
        SRC / "core",
        SRC / "navigation",
        SRC / "imaging",
        SRC / "rendering",
        SRC / "project",
        SRC / "preferences",
    ):
        for path in folder.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            assert "piriview.ui" not in text, str(path)
            assert "MainWindow" not in text, str(path)


def test_ui_does_not_parse_dicom_directly():
    for path in (SRC / "ui").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "pydicom" not in text, str(path)
        assert "dcmread" not in text, str(path)


def test_other_subsystems_use_the_navigation_service_boundary():
    for path in SRC.rglob("*.py"):
        if path.is_relative_to(SRC / "navigation"):
            continue
        text = path.read_text(encoding="utf-8")
        assert "Nav2NavigationCore" not in text, str(path)
        assert "navigation.core" not in text, str(path)
        assert "navigation._core" not in text, str(path)


def test_no_versioned_monolithic_source_files():
    assert not list(SRC.glob("PiriView_v*.py"))
