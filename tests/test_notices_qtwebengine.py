"""Tests for the "Third-party components of Qt WebEngine" section of the notices file.

The data is docs/legal/third-party/qtwebengine-components.json and the texts
next to it (see load_qtwebengine_data() in tools/write_third_party_notices.py).
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
from pathlib import Path

import pytest

from tools import write_third_party_notices as notices

DATA_DIR = Path(notices.REPO_ROOT) / "docs" / "legal" / "third-party"


def entry(obligation: str = "text", **extra) -> dict:
    data = {
        "name": "aaa",
        "version": None,
        "chosen": "MIT",
        "obligation": obligation,
        "shared_texts": [],
        "copyright_lines": [],
        "license_text_file": "qtwebengine-aaa-LICENSE.txt" if obligation == "text" else None,
    }
    data.update(extra)
    return data


def write_data(root: Path, components: list[dict], version: str = "6.140.0") -> Path:
    folder = root / "docs" / "legal" / "third-party"
    folder.mkdir(parents=True, exist_ok=True)
    raw = b"Copyright (c) 2001 Somebody\nDo what you like.\n"
    (folder / "qtwebengine-aaa-LICENSE.txt").write_bytes(raw)
    (folder / "qtwebengine-components.json").write_text(
        json.dumps(
            {
                "schema": 1,
                "qtwebengine_version": version,
                "source": "https://example.invalid/licensing.html",
                "qtwebengine_chromium_commit": "0" * 40,
                "components": components,
                "texts": {"qtwebengine-aaa-LICENSE.txt": {"sha256": hashlib.sha256(raw).hexdigest()}},
            }
        ),
        encoding="utf-8",
    )
    return root


def load(root: Path, installed: str = "6.140.0"):
    return notices.load_qtwebengine_data(root, installed)


# --- loading --------------------------------------------------------------------


def test_a_good_data_file_is_loaded_with_its_texts(tmp_path):
    data = load(write_data(tmp_path, [entry()]))

    assert [c.name for c in data.components] == ["aaa"]
    assert data.components[0].text.startswith("Copyright (c) 2001 Somebody")


def test_a_text_that_does_not_match_its_sha256_stops_the_build(tmp_path):
    root = write_data(tmp_path, [entry()])
    (root / "docs/legal/third-party/qtwebengine-aaa-LICENSE.txt").write_bytes(b"changed\n")

    with pytest.raises(notices.QtWebEngineDataError, match="sha256"):
        load(root)


def test_a_missing_text_or_a_damaged_data_file_stops_the_build(tmp_path):
    root = write_data(tmp_path, [entry()])
    (root / "docs/legal/third-party/qtwebengine-aaa-LICENSE.txt").unlink()
    with pytest.raises(notices.QtWebEngineDataError, match="cannot read the Qt WebEngine license"):
        load(root)

    root = write_data(tmp_path / "unlisted", [entry(license_text_file="gone.txt")])
    with pytest.raises(notices.QtWebEngineDataError, match="'texts' table"):
        load(root)

    root = write_data(tmp_path / "shared", [entry("shared", shared_texts=["LGPL-2.1-only"])])
    with pytest.raises(notices.QtWebEngineDataError, match="spdx-LGPL-2.1-only.txt"):
        load(root)

    (root / "docs/legal/third-party/qtwebengine-components.json").write_text("{nope")
    with pytest.raises(notices.QtWebEngineDataError, match="cannot read"):
        load(root)


@pytest.mark.parametrize(
    "bad",
    [
        entry("maybe"),
        entry("text", license_text_file=None),
        entry("shared"),
        entry("public-domain", license_text_file="qtwebengine-aaa-LICENSE.txt"),
    ],
)
def test_a_bad_obligation_stops_the_build(tmp_path, bad):
    with pytest.raises(notices.QtWebEngineDataError, match="obligation"):
        load(write_data(tmp_path, [bad]))


@pytest.mark.parametrize(
    ("bad", "message"),
    [
        (entry("maybe"), "aaa in docs/legal/third-party/qtwebengine-components.json: unknown"),
        (entry("text", license_text_file=None), "obligation 'text' needs 'license_text_file'"),
        (entry("shared"), "obligation 'shared' needs 'shared_texts'"),
        (entry("shared-apache", chosen="Apache-2.0", note="n"), "does not print 'note'"),
        (
            entry("shared-apache", chosen="Apache-2.0", shared_texts=["LGPL-2.1-only"]),
            "does not print 'shared_texts'",
        ),
        (entry("shared-apache"), "needs 'chosen' to be 'Apache-2.0'"),
        (
            entry("public-domain", chosen="Public domain", license_text_file="x.txt"),
            "does not print 'license_text_file'",
        ),
        (entry("public-domain", chosen="Public domain", notice="n"), "does not print 'notice'"),
        (entry("public-domain", chosen="Public domain", note="n"), "does not print 'note'"),
        (
            entry("public-domain", chosen="Public domain", copyright_lines=["Copyright 1"]),
            "does not print 'copyright_lines'",
        ),
        (entry("public-domain"), "needs 'chosen' to be 'Public domain'"),
    ],
)
def test_each_obligation_problem_has_its_own_message(tmp_path, bad, message):
    with pytest.raises(notices.QtWebEngineDataError, match=re.escape(message)):
        load(write_data(tmp_path, [bad]))


def with_text(tmp_path, content: str, **extra) -> Path:
    """A data folder whose one component has *content* as its license text."""
    root = write_data(tmp_path, [entry(**extra)])
    folder = root / "docs/legal/third-party"
    path = folder / "qtwebengine-components.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    for name in ("qtwebengine-aaa-LICENSE.txt", "spdx-MPL-1.1.txt"):
        raw = (content if name.startswith("qtwebengine") else "MPL words\n").encode("utf-8")
        (folder / name).write_bytes(raw)
        document["texts"][name] = {"sha256": hashlib.sha256(raw).hexdigest()}
    path.write_text(json.dumps(document), encoding="utf-8")
    return root


MPL_POINTER = f'[MPL-1.1: see "{notices.SHARED_TEXTS_TITLE}".]\n'


def test_a_pointer_in_a_text_needs_its_id_in_shared_texts(tmp_path):
    with pytest.raises(notices.QtWebEngineDataError, match="points to MPL-1.1"):
        load(with_text(tmp_path / "missing", MPL_POINTER))

    data = load(with_text(tmp_path / "listed", MPL_POINTER, shared_texts=["MPL-1.1"]))
    assert data.referenced_texts == ["MPL-1.1"]


def test_a_text_component_cannot_list_a_shared_text_that_nothing_points_to(tmp_path):
    root = with_text(tmp_path, "plain words\n", shared_texts=["MPL-1.1"])

    with pytest.raises(notices.QtWebEngineDataError, match="no line that points to it"):
        load(root)


@pytest.mark.parametrize("obligation", ["text", "shared"])
def test_the_notice_and_note_of_a_component_with_a_block_are_printed(tmp_path, obligation):
    extra = {"notice": "NOTICE MARKER line", "note": "NOTE MARKER"}
    if obligation == "shared":
        extra.update(obligation="shared", shared_texts=["MPL-1.1"])
    data = load(with_text(tmp_path, "plain words\n", **extra))

    lines = "\n".join(notices.render_qtwebengine(data, {}, {}))

    assert "NOTICE:\nNOTICE MARKER line" in lines
    assert "NOTE MARKER" in lines


def test_a_notice_of_perfetto_reaches_the_notices_file(monkeypatch):
    real = notices.load_qtwebengine_data()
    components = tuple(
        dataclasses.replace(c, notice="PERFETTO NOTICE MARKER") if c.name == "Perfetto" else c
        for c in real.components
    )
    monkeypatch.setattr(
        notices,
        "load_qtwebengine_data",
        lambda: dataclasses.replace(real, components=components),
    )

    text, _ = notices.build_notices()

    assert "NOTICE:\nPERFETTO NOTICE MARKER\n" in block_of(section_of(text), "Perfetto")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d["texts"]["qtwebengine-aaa-LICENSE.txt"].pop("sha256"), "needs 'sha256'"),
        (lambda d: d["texts"].update({"qtwebengine-aaa-LICENSE.txt": "abc"}), "must be an object"),
        (lambda d: d.update(texts=["a"]), "'texts' must be an object"),
        (lambda d: d["components"].append("bbb"), "component number 1 of 'components'"),
        (lambda d: d.update(components=[]), "non-empty list"),
        (lambda d: d.update(components="aaa"), "non-empty list"),
        (
            lambda d: d["components"][0].update(copyright_lines="Copyright (c) 2001"),
            "'copyright_lines' of aaa must be a list",
        ),
        (lambda d: d["components"][0].update(shared_texts=[1]), "'shared_texts' of aaa"),
        (lambda d: d["components"][0].update(license_text_file=["x"]), "'license_text_file' of aaa"),
        (lambda d: d["components"][0].pop("name"), "'name' of component number 0"),
    ],
)
def test_a_data_file_with_the_wrong_structure_stops_the_build(tmp_path, change, message):
    root = write_data(tmp_path, [entry()])
    path = root / "docs/legal/third-party/qtwebengine-components.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    change(document)
    path.write_text(json.dumps(document), encoding="utf-8")

    with pytest.raises(notices.QtWebEngineDataError, match=re.escape(message)):
        load(root)


def test_data_for_another_qt_webengine_version_stops_the_build(tmp_path):
    root = write_data(tmp_path, [entry()])

    with pytest.raises(notices.QtWebEngineDataError, match="Research the component list") as error:
        load(root, "6.140.1")
    assert "6.140.0" in str(error.value) and "6.140.1" in str(error.value)


def test_the_installed_version_is_read_from_the_metadata(tmp_path, monkeypatch):
    root = write_data(tmp_path, [entry()], version="0.0.1")
    monkeypatch.setattr(notices.metadata, "version", lambda name: "0.0.1")

    assert notices.load_qtwebengine_data(root).version == "0.0.1"


def test_main_reports_unusable_component_data_and_writes_nothing(tmp_path, monkeypatch, capsys):
    def broken(*args, **kwargs):
        raise notices.QtWebEngineDataError("the component data is broken")

    monkeypatch.setattr(notices, "load_qtwebengine_data", broken)
    output = tmp_path / "out.txt"

    assert notices.main([str(output)]) == 1
    assert "the component data is broken" in capsys.readouterr().err
    assert not output.exists()


@pytest.mark.parametrize(
    "pointer",
    [
        f'[MPL-1.1: see "{notices.SHARED_TEXTS_TITLE}".]',
        f'License text: LGPL-2.1-only, MPL-1.1, printed under "{notices.SHARED_TEXTS_TITLE}".',
    ],
)
def test_a_pointer_in_the_written_notices_needs_its_text(pointer):
    printed = f"\n{pointer}\n\n--- LGPL-2.1-only ---\ntext\n"
    with pytest.raises(notices.SharedLicenseError, match="MPL-1.1"):
        notices.check_qtwebengine_texts(printed)

    notices.check_qtwebengine_texts(printed + "\n--- MPL-1.1 ---\ntext\n")


def test_render_stops_when_a_pointer_has_no_text_in_the_shared_section():
    real = notices.load_qtwebengine_data()
    # What the loader refuses: a pointer whose id is in no 'shared_texts'.
    broken = tuple(dataclasses.replace(c, shared_texts=()) for c in real.components)
    packages = notices.build_notices()[1]

    with pytest.raises(notices.SharedLicenseError, match="LGPL"):
        notices.render(packages, qtwebengine=dataclasses.replace(real, components=broken))


# --- the real data file and the file built from it ------------------------------


@pytest.fixture(scope="module")
def document():
    return json.loads((DATA_DIR / "qtwebengine-components.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def built():
    text, _ = notices.build_notices()
    return text


def section_of(text: str) -> str:
    start = text.index(f"\n{notices.QTWEBENGINE_TITLE}\n{notices._RULE}\n")
    return text[start : text.index(f"\n{notices.SHARED_TEXTS_TITLE}\n{notices._RULE}\n", start)]


def block_of(section: str, title: str) -> str:
    """The part of *section* under the heading of *title*, up to the next component heading.

    A license text may hold lines of dashes itself, so the end is the next
    heading of a component, not the next rule.
    """
    rule = notices._THIN_RULE
    start = section.index(f"\n{rule}\n{title}\n{rule}\n") + 2 * len(rule) + len(title) + 4
    ends = [
        section.find(f"\n{rule}\n{component.title}\n{rule}\n", start)
        for component in notices.load_qtwebengine_data().components
    ]
    return section[start : min((end for end in ends if end >= 0), default=len(section))]


def test_every_text_of_the_data_file_is_pinned_and_every_pinned_text_is_used(document):
    used = {c["license_text_file"] for c in document["components"] if c["license_text_file"]}
    used |= {
        f"spdx-{ident}.txt"
        for c in document["components"]
        for ident in c["shared_texts"]
        if ident != "Apache-2.0"
    }
    assert set(document["texts"]) == used
    on_disk = {
        path.name for pattern in ("qtwebengine-*.txt", "spdx-*.txt") for path in DATA_DIR.glob(pattern)
    }
    assert on_disk == used
    for name, pinned in document["texts"].items():
        raw = (DATA_DIR / name).read_bytes()
        assert b"\r" not in raw and raw.decode("utf-8"), name
        assert hashlib.sha256(raw).hexdigest() == pinned["sha256"], name
        assert pinned["source"], name


def uncommented(text: str) -> str:
    """*text* without comment marks, on one line."""
    return " ".join(notices._COMMENT_MARKS.sub("", text).split())


def is_listed(section: str, component: dict) -> bool:
    """Whether *section* has the entry of *component*: its own line or heading."""
    name = component["name"]
    if component["obligation"] == "shared-apache":
        return f"\n- {name}\n" in section
    if component["obligation"] == "public-domain":
        start = section.index("Components in the public domain (")
        listed = " ".join(section[start : section.index("\n\n", start)].split("\n")[2:])
        return name in listed.split(", ")
    rule = notices._THIN_RULE
    return f"\n{rule}\n{name}\n{rule}\n" in section


def test_a_name_that_is_part_of_another_name_is_not_taken_for_it(document, built):
    ink = next(c for c in document["components"] if c["name"] == "Ink")
    section = section_of(built)
    assert is_listed(section, ink)
    assert "- Ink Stroke Modeler\n" in section

    assert not is_listed(re.sub(r"\n- Ink\n", "\n", section), ink)


def test_every_component_of_the_data_file_is_in_the_section(document, built):
    section = section_of(built)

    assert len(document["components"]) == 126
    assert len({c["name"] for c in document["components"]}) == 126
    for component in document["components"]:
        assert is_listed(section, component), component["name"]


def test_every_component_with_a_text_of_its_own_carries_it_in_the_output(document, built):
    section = section_of(built)
    whole = uncommented(built)
    own = [c for c in document["components"] if c["obligation"] in ("text", "shared")]

    assert len(own) == 89
    for component in own:
        name = component["name"]
        block = block_of(section, name)
        deduplicated = False
        if component["license_text_file"]:
            label = f"--- license text of {name}"
            raw = (DATA_DIR / component["license_text_file"]).read_bytes()
            full = f"\n{label} ---\n{notices._normalise_text(raw)}" in block
            same = f"\n{label} (same text as " in block
            wording = (
                f"\n{label} ---\n" in block
                and "[The permission notice and conditions are word for word those of\n" in block
                and "; only the copyright notice differs.]" in block
            )
            assert full or same or wording, name
            deduplicated = same
        # A pointer to the same text carries no lines of its own: they are where it points.
        if component["obligation"] == "shared":
            ids = ", ".join(component["shared_texts"])
            assert f"License text: {ids}, printed under " in block, name
        where = whole if deduplicated else uncommented(block)
        for line in component["copyright_lines"]:
            assert " ".join(line.split()) in where, (name, line)


def test_the_copyright_lines_of_the_apache_components_are_in_the_output(document, built):
    listed = uncommented(section_of(built))

    for component in document["components"]:
        if component["obligation"] == "shared-apache":
            for line in component["copyright_lines"]:
                assert " ".join(line.split()) in listed, (component["name"], line)


# UTF-8 that was read as Latin-1 or Windows-1252 and written out again.
_DOUBLE_ENCODED = re.compile(
    "\u00c3[\u0080-\u00bf\u0152\u0153\u0160\u0161\u0178\u017d\u017e\u0192\u02c6\u02dc\u2013-\u2122]"
    "|\u00c2[\u0080-\u00bf]|\u00e2\u20ac|\u00e2\u0080|\ufffd"
)


def test_no_text_of_the_data_is_double_encoded(document):
    names = ["qtwebengine-components.json", *document["texts"]]

    for name in names:
        found = _DOUBLE_ENCODED.findall((DATA_DIR / name).read_text(encoding="utf-8"))
        assert not found, (name, found)


def test_hunspell_is_used_under_the_lgpl_with_the_myspell_license(built):
    block = block_of(section_of(built), "hunspell")

    assert "License: LGPL-2.1\n" in block
    assert "modified version" in block
    assert "Németh László" in block
    assert "3. All modifications to the source code must be clearly marked" in block
    assert "Kevin B. Hendricks" in block
    assert "MOZILLA PUBLIC LICENSE" not in block


def test_the_data_file_says_how_it_is_maintained(document):
    assert set(document["obligation_values"]) == set(notices._QTWEBENGINE_OBLIGATIONS)
    assert "To upgrade" in document["purpose"]
    assert document["completed_from_note"]
    assert "doubly encoded" in document["text_note"]


def test_speech_dispatcher_refers_to_the_shared_lgpl_like_hunspell(built):
    section = section_of(built)

    for name in ("Speech Dispatcher", "hunspell"):
        block = block_of(section, name)
        assert block.startswith("License: LGPL-2.1\nLicense text: LGPL-2.1-only, printed under ")
    assert "license text of Speech Dispatcher" not in section


def test_the_public_domain_components_are_listed_without_texts(built):
    section = section_of(built)
    start = section.index("Components in the public domain (5)")
    listed = " ".join(section[start : section.index("\n\n", start)].split())

    for name in (
        "C++ Big Interger Library",
        "C++ Signal/Slot Library",
        "LZMA SDK",
        "spl sqrt floor",
        "sqlite",
    ):
        assert name in listed


def test_the_copyright_lines_completed_from_the_source_code_are_printed(built):
    section = section_of(built)

    assert "Brailcom, o.p.s." in block_of(section, "Speech Dispatcher")
    assert "Copyright 2020-2024 Junekey Jeon" in block_of(section, "dragonbox")
    assert "    Copyright 2004-2011 Selenium committers" in section


def test_every_referenced_standard_text_is_printed_exactly_once(built):
    data = notices.load_qtwebengine_data()

    assert data.referenced_texts == ["LGPL-2.0-only", "LGPL-2.1-only"]
    for ident in data.referenced_texts:
        assert built.count(f"\n--- {ident} ---\n") == 1
        assert built.count(data.standard_texts[ident]) == 1
    assert built.count(f"\n--- {notices.APACHE_TITLE} ---\n") == 1
    assert "MOZILLA PUBLIC LICENSE" not in built
    assert "--- MPL-1.1 ---" not in built


def test_the_lgpl_appendix_is_only_in_the_shared_texts(built):
    # It is part of the LGPL 2.0 and 2.1 texts, which the shared section prints.
    assert built.count("How to Apply These Terms to Your New Libraries") == 2
    assert "How to Apply These Terms" not in section_of(built)


def test_the_section_stays_within_its_size_budget(built):
    # Measured with Qt WebEngine 6.140.0 on 2026-12-24: 180,628 bytes; the limit
    # is 7.4% above that. The budget of the whole file is in
    # test_third_party_notices.py.
    assert len(section_of(built).encode("utf-8")) <= 194_000
