"""Pin the two separately supplied reader assets to this Help edition."""
import hashlib
import json

MANUAL = "PiriView_User_Manual.pdf"
TUTORIALS = "PiriView_Tutorial_Dataset.zip"
SHA256 = {
    MANUAL: "c8c436cea660c595b4ff15a5b3a52d41ee541020901f5f9dcc74e738bb7e013e",
    TUTORIALS: "ea8c10d0dcdb3e0e72b8592702fd38079ac832b4ab51c720919381e151daeaf1",
}


def check_assets(folder):
    for name, expected in SHA256.items():
        path = folder / name
        if not path.is_file():
            raise FileNotFoundError(f"Extract the complete kit. Missing {path}")
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise ValueError(f"Wrong edition or damaged file: {path}")


def check_help(source, installed):
    """Check completeness in the forward direction, including topics absent from a wheel."""
    def compare(name):
        original, copy = source / name, installed / name
        if not copy.is_file() or original.read_bytes() != copy.read_bytes():
            raise ValueError(f"Missing or different offline Help file: {name}")

    for pattern in ("*.md", "CITATION.cff", "LICENSE", "licenses/*.txt", "docs/*.md",
                    "account.example.json", "docs/ai/MODEL_REGISTRY.md", "docs/catalogue.json",
                    "docs/manual/*.md", "docs/reference/*.md", "docs/assets/manual/*.png"):
        for path in source.glob(pattern):
            compare(path.relative_to(source))
    catalogue = json.loads((installed / "docs/catalogue.json").read_text("utf-8"))
    topics = catalogue["topics"]
    figures = {stem for item in topics.values() for stem in item["figures"]}
    if not catalogue["synonyms"] or (len(topics), len(catalogue["faq"]), len(figures)) != (727, 381, 490):
        raise ValueError("The offline catalogue does not match the bundled manual edition")
    for item in topics.values():
        if not (installed / item["path"]).is_file():
            raise FileNotFoundError(item["path"])
    for stem in figures:
        path = installed / "docs/assets/manual" / (stem + ".png")
        if not path.is_file():
            raise FileNotFoundError(path)
    print(f"Packaged Help: {len(topics)} topics, {len(figures)} figures, "
          f"{len(catalogue['faq'])} FAQ answers", flush=True)
