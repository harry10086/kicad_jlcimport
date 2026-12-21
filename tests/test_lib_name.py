"""Tests for library-name validation across the core and all three front-ends."""

import os
import re
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from kicad_jlcimport import importer
from kicad_jlcimport.kicad import library
from kicad_jlcimport.kicad.library import LibraryNameError, validate_lib_name

BAD_NAMES = [
    "",
    "   ",
    "../escaped",
    "a/b",
    "a\\b",
    "Lib:Sub",
    'My "Lib',
    "a<b",
    "a>b",
    "a|b",
    "a?b",
    "a*b",
    "${HOME}",
    "$(KIPRJMOD)",
    "tab\there",
    "new\nline",
    "del\x7f",
    ".",
    "..",
    "Lib.",
    "CON",
    "con",
    "LPT1",
    "CON.backup",
    "NUL.txt",
    "con .x",
    "COM\u00b9",
    "LPT\u00b3",
]


class TestValidateLibName:
    @pytest.mark.parametrize(
        "name",
        ["JLCImport", "My Lib", "Lib-2.0", "lib_v3", "Bibliothèque", "Lib (Power)", "Lib$", "CONSOLE", "Console.lib"],
    )
    def test_accepts_safe_names(self, name):
        assert validate_lib_name(name) == name

    def test_strips_surrounding_whitespace(self):
        assert validate_lib_name("  MyLib  ") == "MyLib"

    @pytest.mark.parametrize("name", BAD_NAMES)
    def test_rejects_unsafe_names(self, name):
        with pytest.raises(LibraryNameError):
            validate_lib_name(name)

    def test_error_names_the_offending_character(self):
        with pytest.raises(LibraryNameError, match="':'"):
            validate_lib_name("Lib:Sub")

    @pytest.mark.parametrize("value", [123, 1.5, ["Lib"], {"name": "Lib"}])
    def test_rejects_non_text(self, value):
        with pytest.raises(LibraryNameError, match="must be text"):
            validate_lib_name(value)

    def test_none_is_empty(self):
        with pytest.raises(LibraryNameError, match="empty"):
            validate_lib_name(None)

    def test_is_a_value_error(self):
        assert issubclass(LibraryNameError, ValueError)


class TestCoreBackstops:
    def test_ensure_lib_structure_refuses_path_escape(self, tmp_path):
        base = tmp_path / "project"
        base.mkdir()
        with pytest.raises(LibraryNameError):
            library.ensure_lib_structure(str(base), "../escaped")
        assert os.listdir(str(tmp_path)) == ["project"]
        assert os.listdir(str(base)) == []

    def test_lib_table_refuses_bad_name_and_leaves_table(self, tmp_path):
        table = tmp_path / "sym-lib-table"
        original = (
            '(sym_lib_table\n  (version 7)\n  (lib (name "Other")(type "KiCad")(uri "/x")(options "")(descr ""))\n)\n'
        )
        table.write_text(original)
        with pytest.raises(LibraryNameError):
            library._update_lib_table(str(table), "sym_lib_table", 'My "Lib', "KiCad", "/y")
        assert table.read_text() == original

    def test_lib_table_escapes_uri(self, tmp_path):
        table = tmp_path / "sym-lib-table"
        library._update_lib_table(str(table), "sym_lib_table", "JLCImport", "KiCad", '/Users/a"b/JLCImport.kicad_sym')
        text = table.read_text()
        # Read the value back the way KiCad's s-expression reader does.
        raw = re.search(r'\(uri "((?:[^"\\]|\\.)*)"\)', text).group(1)
        assert re.sub(r"\\(.)", r"\1", raw) == '/Users/a"b/JLCImport.kicad_sym'
        assert text.count("(lib ") == 1


class TestImportComponentValidatesFirst:
    def test_bad_name_raises_before_fetch(self, tmp_path, monkeypatch):
        fetched = []
        monkeypatch.setattr(importer, "fetch_full_component", lambda lcsc: fetched.append(lcsc))
        with pytest.raises(LibraryNameError):
            importer.import_component("C123", str(tmp_path), "../escaped", log=lambda m: None)
        assert fetched == []
        assert os.listdir(str(tmp_path)) == []


class TestCli:
    def test_bad_lib_name_exits_with_error(self, tmp_path, monkeypatch, capsys):
        import kicad_jlcimport.cli as cli

        monkeypatch.setattr(importer, "fetch_full_component", MagicMock(side_effect=AssertionError("fetched")))
        args = SimpleNamespace(
            part="C123",
            show=None,
            output=None,
            project=str(tmp_path),
            global_dest=False,
            overwrite=False,
            lib_name='My "Lib',
            kicad_version=9,
        )
        with pytest.raises(SystemExit) as exc:
            cli.cmd_import(args)
        assert exc.value.code == 1
        out = capsys.readouterr().out
        assert "Library name" in out
        assert "--lib-name" in out
        assert "jlcimport.json" in out
        assert os.listdir(str(tmp_path)) == []
