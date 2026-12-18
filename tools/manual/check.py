"""Check source links and reader metadata. List outstanding IDs on request."""
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent


def read(path):
    return path.read_text(encoding="utf-8")


def unique(pairs):
    entries = dict(pairs)
    if len(entries) != len(pairs):
        raise ValueError("Duplicate key in catalogue")
    return entries


def load(path):
    return json.loads(read(path), object_pairs_hook=unique)


def records(name):
    return unique([line.split("\t", 1) for line in read(HERE / name).splitlines()])


def check(pending=False):
    data = load(ROOT / "docs/catalogue.json")
    groups = load(HERE / "sections.json")
    features = records("features.tsv")
    questions = records("questions.tsv")
    topics = data["topics"]
    figures, mapped = set(), set()
    seen = set()
    guide = ROOT / "docs/USER_GUIDE.md"
    paths = [guide, ROOT / "FAQ.md"]
    for key, entry in topics.items():
        path = ROOT / entry["path"]
        assert path.stem == key and path not in paths, key
        paths.append(path)
        assert path.relative_to(guide.parent).as_posix() in read(guide), key
        text = read(path)
        assert text.splitlines()[0] == "# " + entry["title"], key
        assert entry["verification"] and entry["status"], key
        assert all(t in topics for t in entry["related"]), key
        assert not entry["requires"] or entry["requires"] in topics, key
        assert set(entry["features"]) <= features.keys(), key
        mapped.update(entry["features"])
        found = re.findall(r"^!\[Figure (\d+)\. .+?\]\(\.\./assets/manual/([a-z0-9-]+)\.png\)$", text, re.M)
        assert [f for n, f in found] == entry["figures"], key
        for n, figure in found:
            assert n not in seen and figure not in figures, figure
            seen.add(n)
            figures.add(figure)
    assert seen == {str(i+1) for i in range(len(seen))}
    assert figures == {p.stem for p in (ROOT / "docs/assets/manual").glob("*.png")}
    assert {p for folder in ("manual", "reference")
            for p in (ROOT / "docs" / folder).glob("*.md")} == set(paths[2:])
    for path in paths:
        for link in re.findall(r"\]\(([^)]+)\)", read(path)):
            if link.startswith("https://"):
                continue
            target = (path.parent / link).resolve()
            assert target.is_relative_to(ROOT) and target.is_file(), (path, link)
            current = target
            while current != ROOT:
                assert current.name in {f.name for f in current.parent.iterdir()}, current
                current = current.parent
    parts = re.split(r"^### ", read(ROOT / "FAQ.md"), flags=re.M)[1:]
    headings = unique([(part.splitlines()[0], part) for part in parts])
    assert len(headings) == len(data["faq"])
    for q in data["faq"].values():
        body = headings.pop(q["heading"])
        assert q["topics"] and all(topics[t]["path"] in body for t in q["topics"])
    for key in features:
        assert key.split("-")[0] in groups["sections"], key
    print(len(topics), "topics,", len(figures), "figures,", len(parts), "answers,",
          len(mapped), "feature links by distinct ID. A link does not imply full coverage.")
    if pending:
        for name, items, linked in (("Feature", features, mapped), ("Question", questions, data["faq"])):
            for key, label in items.items():
                if key not in linked:
                    print(name, key, label, sep="\t")
        for question in groups["open_questions"]:
            print("Check", question, sep="\t")


if __name__ == "__main__":
    check("--pending" in sys.argv)
