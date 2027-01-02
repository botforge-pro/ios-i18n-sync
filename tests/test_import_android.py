"""Tests for taking strings back from Android resources and for renaming a key."""

import json
import shutil
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from i18n_sync import I18nSync
from i18n_sync.cli import cli


@pytest.fixture
def temp_dir():
    temp = tempfile.mkdtemp()
    yield Path(temp)
    shutil.rmtree(temp)


@pytest.fixture
def yaml_path(temp_dir):
    path = temp_dir / "translations.yaml"
    path.write_text(
        yaml.dump(
            {
                "Localizable": {
                    "save": {"en": "Save", "ru": "Сохранить", "id": "Simpan"},
                    "cacheSummary": {
                        "en": "%lld files of %lld (%@)",
                        "ru": "%lld файлов из %lld (%@)",
                        "id": "%lld file dari %lld (%@)",
                    },
                },
                "Plurals": {
                    "points": {
                        "en": {"one": "%lld point", "other": "%lld points"},
                    },
                },
            },
            allow_unicode=True,
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    return path


def write_resources(res, folder, body):
    path = res / folder / "strings.xml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f'<?xml version="1.0" encoding="utf-8"?>\n<resources>\n{body}\n</resources>\n',
        encoding="utf-8",
    )


def plural(name, **items):
    rows = "".join(f'<item quantity="{q}">{text}</item>' for q, text in items.items())
    return f'<plurals name="{name}">{rows}</plurals>'


@pytest.fixture
def res(temp_dir):
    path = temp_dir / "res"
    write_resources(
        path,
        "values",
        '<string name="noAccount">Couldn\\\'t find a \\"Google\\" account</string>'
        '<string name="introFree">Free for %1$s, then %2$s\\u2026</string>'
        + plural(
            "cacheSummary",
            one="%1$d file of %2$d (%3$s)",
            other="%1$d files of %2$d (%3$s)",
        )
        + plural("progress", one="%1$d of %2$d text", other="%1$d of %2$d texts")
        + plural(
            "club", one="Open a text every day.", other="Open a text every %d days."
        ),
    )
    write_resources(
        path,
        "values-ru",
        '<string name="noAccount">Не нашли аккаунт</string>'
        + plural(
            "cacheSummary",
            one="%1$d файл из %2$d (%3$s)",
            few="%1$d файла из %2$d (%3$s)",
            many="%1$d файлов из %2$d (%3$s)",
            other="%1$d файла из %2$d (%3$s)",
        )
        + plural(
            "progress",
            one="%1$d из %2$d текста",
            few="%1$d из %2$d текстов",
            many="%1$d из %2$d текстов",
            other="%1$d из %2$d текста",
        ),
    )
    write_resources(
        path,
        "values-in",
        '<string name="noAccount">Akun tidak ditemukan</string>'
        + plural("cacheSummary", other="%1$d file dari %2$d (%3$s)")
        + plural("progress", other="%2$d teks, dibuka %1$d"),
    )
    write_resources(path, "values-zh", '<string name="noAccount">未找到</string>')
    return path


def read(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def test_a_string_comes_back_in_every_language_without_android_escapes(yaml_path, res):
    I18nSync(yaml_path=yaml_path).import_android(res, ["noAccount", "introFree"])

    strings = read(yaml_path)["Localizable"]
    assert strings["noAccount"] == {
        "en": 'Couldn\'t find a "Google" account',
        "id": "Akun tidak ditemukan",
        "ru": "Не нашли аккаунт",
    }
    assert strings["introFree"] == {"en": "Free for %1$@, then %2$@…"}


def test_a_plural_with_one_number_keeps_its_items_as_forms(yaml_path, res):
    I18nSync(yaml_path=yaml_path).import_android(res, ["club"])

    assert read(yaml_path)["Plurals"]["club"] == {
        "en": {"one": "Open a text every day.", "other": "Open a text every %lld days."}
    }


def test_a_plural_of_several_numbers_counts_the_one_its_forms_change_with(
    yaml_path, res
):
    I18nSync(yaml_path=yaml_path).import_android(res, ["cacheSummary", "progress"])

    data = read(yaml_path)
    assert "cacheSummary" not in data["Localizable"]
    assert data["Plurals"]["cacheSummary"]["ru"] == {
        "one": "%lld файл",
        "few": "%lld файла",
        "many": "%lld файлов",
        "other": "%lld файла",
        "_format_key": "%1$#@count@ из %2$lld (%3$@)",
    }
    assert data["Plurals"]["progress"]["en"] == {
        "one": "%lld text",
        "other": "%lld texts",
        "_format_key": "%1$lld of %2$#@count@",
    }
    assert data["Plurals"]["progress"]["id"] == {
        "other": "%lld",
        "_format_key": "%2$#@count@ teks, dibuka %1$lld",
    }


def elements(path, keys):
    return {
        (element.tag, element.get("name")): (
            [(item.get("quantity"), item.text) for item in element]
            if element.tag == "plurals"
            else element.text
        )
        for element in ET.parse(path).getroot()
        if element.get("name") in keys
    }


def test_apply_android_writes_back_what_was_taken(yaml_path, res, temp_dir):
    keys = ["noAccount", "cacheSummary", "progress", "club"]
    I18nSync(yaml_path=yaml_path).import_android(res, keys)
    written = temp_dir / "written"

    I18nSync(yaml_path=yaml_path).apply_android(res_path=written)

    for folder in ["values", "values-ru", "values-in"]:
        assert elements(written / folder / "strings.xml", keys) == elements(
            res / folder / "strings.xml", keys
        )


def test_android_round_trip_keeps_format_widths(yaml_path, temp_dir):
    res = temp_dir / "res"
    write_resources(
        res,
        "values",
        '<string name="time">%1$02d:%2$02d</string>'
        '<string name="score">%1$-8s %2$+05d</string>',
    )
    keys = ["time", "score"]
    I18nSync(yaml_path=yaml_path).import_android(res, keys)
    written = temp_dir / "written"
    I18nSync(yaml_path=yaml_path).apply_android(res_path=written)

    assert elements(written / "values/strings.xml", keys) == elements(
        res / "values/strings.xml", keys
    )


def test_the_catalog_gets_the_plural_as_a_substitution(yaml_path, res, temp_dir):
    I18nSync(yaml_path=yaml_path).import_android(res, ["progress"])
    resources = temp_dir / "Resources"
    resources.mkdir()
    (resources / "Localizable.xcstrings").write_text(
        json.dumps({"sourceLanguage": "en", "strings": {}, "version": "1.0"}),
        encoding="utf-8",
    )

    I18nSync(yaml_path=yaml_path, resources_path=resources).apply()

    catalog = json.loads((resources / "Localizable.xcstrings").read_text())
    english = catalog["strings"]["progress"]["localizations"]["en"]
    assert english["stringUnit"]["value"] == "%1$lld of %2$#@count@"
    assert english["substitutions"]["count"]["argNum"] == 2


def test_a_key_missing_from_the_default_folder_is_named_and_nothing_changes(
    yaml_path, res
):
    before = yaml_path.read_text(encoding="utf-8")

    with pytest.raises(ValueError, match="No such key in .*strings.xml: nowhere$"):
        I18nSync(yaml_path=yaml_path).import_android(res, ["noAccount", "nowhere"])

    assert yaml_path.read_text(encoding="utf-8") == before


def test_a_string_with_markup_is_refused(yaml_path, temp_dir):
    res = temp_dir / "res"
    write_resources(res, "values", '<string name="bold">A <b>bold</b> word</string>')

    with pytest.raises(ValueError, match="bold in .* holds markup"):
        I18nSync(yaml_path=yaml_path).import_android(res, ["bold"])


def test_a_renamed_key_keeps_its_strings_or_its_plural(yaml_path):
    sync = I18nSync(yaml_path=yaml_path)
    sync.rename_key("save", "ios_save")
    sync.rename_key("points", "android_points")

    data = read(yaml_path)
    assert list(data["Localizable"]) == ["ios_save", "cacheSummary"]
    assert data["Localizable"]["ios_save"]["ru"] == "Сохранить"
    assert data["Plurals"] == {
        "android_points": {"en": {"one": "%lld point", "other": "%lld points"}}
    }


@pytest.mark.parametrize(
    "old, new, error",
    [("sav", "ios_save", "No such key: sav"), ("save", "points", "points is already")],
)
def test_renaming_a_missing_key_or_onto_a_key_is_refused(yaml_path, old, new, error):
    before = yaml_path.read_text(encoding="utf-8")

    with pytest.raises(ValueError, match=error):
        I18nSync(yaml_path=yaml_path).rename_key(old, new)

    assert yaml_path.read_text(encoding="utf-8") == before


def test_the_commands_run_from_the_command_line(yaml_path, res):
    runner = CliRunner()

    imported = runner.invoke(
        cli, ["import-android", "-i", str(yaml_path), "--res", str(res), "noAccount"]
    )
    renamed = runner.invoke(
        cli, ["rename-key", "-i", str(yaml_path), "noAccount", "android_noAccount"]
    )

    assert imported.exit_code == 0, imported.output
    assert renamed.exit_code == 0, renamed.output
    assert read(yaml_path)["Localizable"]["android_noAccount"]["id"] == (
        "Akun tidak ditemukan"
    )


def test_markup_in_a_key_not_asked_for_is_left_alone(yaml_path, temp_dir):
    res = temp_dir / "res"
    write_resources(
        res,
        "values",
        '<string name="plain">Plain</string><string name="bold">A <b>b</b></string>',
    )

    I18nSync(yaml_path=yaml_path).import_android(res, ["plain"])

    assert read(yaml_path)["Localizable"]["plain"] == {"en": "Plain"}


def test_a_percent_sign_in_words_is_not_a_specifier(yaml_path, temp_dir):
    res = temp_dir / "res"
    write_resources(
        res, "values", '<string name="sale">100% secure, 50% discount</string>'
    )

    I18nSync(yaml_path=yaml_path).import_android(res, ["sale"])

    assert read(yaml_path)["Localizable"]["sale"] == {"en": "100% secure, 50% discount"}


def test_whitespace_collapses_as_android_shows_it(yaml_path, temp_dir):
    res = temp_dir / "res"
    write_resources(
        res,
        "values",
        '<string name="wrapped">\n    Hello\n    world\n</string>'
        '<string name="quoted">"Hello world"</string>',
    )

    I18nSync(yaml_path=yaml_path).import_android(res, ["wrapped", "quoted"])

    strings = read(yaml_path)["Localizable"]
    assert strings["wrapped"] == {"en": "Hello world"}
    assert strings["quoted"] == {"en": "Hello world"}


def test_spaces_only_quotes_keep_are_refused(yaml_path, temp_dir):
    res = temp_dir / "res"
    write_resources(res, "values", '<string name="quoted">"  two  spaces "</string>')

    with pytest.raises(ValueError, match="keeps its spaces in quotes"):
        I18nSync(yaml_path=yaml_path).import_android(res, ["quoted"])


@pytest.mark.parametrize("text", ["One\\\\nTwo", "Tab\\\\there", "C:\\\\\\\\Two"])
def test_an_escape_ios_would_show_as_written_is_refused(yaml_path, temp_dir, text):
    res = temp_dir / "res"
    write_resources(res, "values", f'<string name="path">{text}</string>')

    with pytest.raises(ValueError, match="cannot carry"):
        I18nSync(yaml_path=yaml_path).import_android(res, ["path"])


@pytest.mark.parametrize(
    "items, format_key",
    [
        (
            {"one": "%1$d/%2$d file", "other": "%1$d/%2$d files"},
            "%1$lld/%2$#@count@",
        ),
        ({"other": "%1$d件中%2$d件"}, "%1$lld%2$#@count@"),
    ],
)
def test_a_counted_number_right_after_another_still_splits(
    yaml_path, temp_dir, items, format_key
):
    res = temp_dir / "res"
    write_resources(
        res,
        "values",
        plural("progress", one="%1$d of %2$d text", other="%1$d of %2$d texts"),
    )
    write_resources(res, "values-ru", plural("progress", **items))

    I18nSync(yaml_path=yaml_path).import_android(res, ["progress"])

    assert read(yaml_path)["Plurals"]["progress"]["ru"]["_format_key"] == format_key


def test_a_key_that_is_a_plural_in_one_folder_and_a_string_in_another_is_refused(
    yaml_path, temp_dir
):
    res = temp_dir / "res"
    write_resources(res, "values", plural("club", one="a day", other="%d days"))
    write_resources(res, "values-ru", '<string name="club">дни</string>')
    before = yaml_path.read_text(encoding="utf-8")

    with pytest.raises(ValueError, match="club is a <plurals> .* not in ru"):
        I18nSync(yaml_path=yaml_path).import_android(res, ["club"])

    assert yaml_path.read_text(encoding="utf-8") == before


def test_xml_that_does_not_parse_is_named(yaml_path, temp_dir):
    res = temp_dir / "res"
    write_resources(res, "values", '<string name="k">a & b</string>')

    with pytest.raises(ValueError, match="not well-formed XML"):
        I18nSync(yaml_path=yaml_path).import_android(res, ["k"])


def test_a_key_of_another_section_is_refused(temp_dir, res):
    path = temp_dir / "plist.yaml"
    path.write_text(
        yaml.dump({"InfoPlist": {"noAccount": {"en": "Info"}}}), encoding="utf-8"
    )

    with pytest.raises(ValueError, match="noAccount in InfoPlist"):
        I18nSync(yaml_path=path).import_android(res, ["noAccount"])


def test_a_values_folder_named_after_the_default_language_is_not_read(yaml_path, res):
    write_resources(res, "values-en", '<string name="noAccount">en folder</string>')

    I18nSync(yaml_path=yaml_path).import_android(res, ["noAccount"])

    assert read(yaml_path)["Localizable"]["noAccount"]["en"] == (
        'Couldn\'t find a "Google" account'
    )
