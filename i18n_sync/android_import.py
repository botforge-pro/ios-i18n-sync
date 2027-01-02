"""Reading strings and plurals of Android resources back into the YAML's form."""

import re
import xml.etree.ElementTree as ET
from pathlib import Path

from .catalog import FORMAT_SPECIFIER, INTEGER_SPECIFIER, fill_plural_variable

# Import and export must agree on the position, flags, width and precision.
ANDROID_FORMAT_PREFIX = r"%%|%(\d+\$)?([-+0#,(]*\d*(?:\.\d+)?)"
ANDROID_SPECIFIER = re.compile(ANDROID_FORMAT_PREFIX + r"([bBhHsScCdoxXeEfgGaA])")
LAYOUT_ESCAPE = re.compile(r"\\[nt\\]")
ANDROID_ESCAPE = re.compile(r"\\(u[0-9a-fA-F]{4}|['\"@?])")
COUNT_NAME = "count"
WORD_END = re.compile(r"[\s.,;:!?()/，。、]")


def commonprefix(texts: list[str]) -> str:
    """The longest start all texts share."""
    first, last = min(texts), max(texts)
    length = next(
        (i for i, (a, b) in enumerate(zip(first, last)) if a != b), len(first)
    )
    return first[:length]


def android_language(folder: str, folders_of_languages: dict[str, str]) -> str:
    """The YAML language a values folder holds, such as id for values-in."""
    qualifier = folder.removeprefix("values").removeprefix("-")
    for lang, known in folders_of_languages.items():
        if known == qualifier:
            return lang
    if qualifier.startswith("b+"):
        return "-".join(qualifier[2:].split("+"))
    return qualifier.replace("-r", "-")


def read_android_resources(
    path: Path, keys: list[str]
) -> dict[str, str | dict[str, str]]:
    """The strings and plurals of keys in one strings.xml, in the YAML's form."""
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as e:
        raise ValueError(f"{path} is not well-formed XML: {e}") from e
    resources = {}
    for element in root:
        name = element.get("name")
        if name not in keys:
            continue
        if element.tag == "string":
            resources[name] = _text(element, name, path)
        elif element.tag == "plurals":
            resources[name] = {
                item.get("quantity"): _text(item, name, path) for item in element
            }
    return resources


def _text(element: ET.Element, name: str, path: Path) -> str:
    if len(element):
        raise ValueError(f"{name} in {path} holds markup, which the YAML cannot carry")
    text = element.text or ""
    if len(text) > 1 and text[0] == '"' and text[-1] == '"':
        text = text[1:-1]
        if text != " ".join(text.split()):
            raise ValueError(
                f"{name} in {path} keeps its spaces in quotes, "
                "which apply-android does not write"
            )
    else:
        text = " ".join(text.split())
    if LAYOUT_ESCAPE.search(text):
        raise ValueError(
            f"{name} in {path} holds \\n, \\t or \\\\, which the YAML cannot carry "
            "to both platforms"
        )
    text = ANDROID_ESCAPE.sub(_unescape, text)
    return ANDROID_SPECIFIER.sub(_ios_specifier, text)


def _unescape(match: re.Match) -> str:
    escaped = match.group(1)
    if escaped.startswith("u"):
        return chr(int(escaped[1:], 16))
    return escaped


def _ios_specifier(match: re.Match) -> str:
    if match.group(0) == "%%":
        return "%%"
    conversion = {"s": "@", "d": "lld"}.get(match.group(3), match.group(3))
    return f"%{match.group(1) or ''}{match.group(2)}{conversion}"


def plural_forms(key: str, items_by_lang: dict[str, dict[str, str]], source_lang: str):
    """YAML plural forms of every language, with a format key where needed.

    A plural with one number keeps its items as forms. Where an item has more
    numbers, the forms hold only the words around the counted one, and a
    format key holds the rest. Android does not say which number picks the
    form, so the one that stands where the items of a language first differ
    is taken.
    """
    if all(
        len(_numbers(text)) <= 1
        for items in items_by_lang.values()
        for text in items.values()
    ):
        return {lang: dict(items) for lang, items in items_by_lang.items()}
    argument = _counted_argument(key, items_by_lang, source_lang)
    return {
        lang: _split(key, lang, items, argument)
        for lang, items in items_by_lang.items()
    }


def _numbers(text: str) -> list[re.Match]:
    return [m for m in INTEGER_SPECIFIER.finditer(text) if m.group(0) != "%%"]


def _argument(match: re.Match, text: str) -> int:
    if match.group(1):
        return int(match.group(1)[:-1])
    specifiers = [m for m in FORMAT_SPECIFIER.finditer(text) if m.group(0) != "%%"]
    return next(i for i, m in enumerate(specifiers, 1) if m.start() == match.start())


def _counted_argument(key: str, items_by_lang: dict, source_lang: str) -> int:
    languages = [source_lang] + sorted(set(items_by_lang) - {source_lang})
    for lang in languages:
        texts = list(dict.fromkeys(items_by_lang.get(lang, {}).values()))
        if len(texts) < 2:
            continue
        differs = len(commonprefix(texts))
        text = items_by_lang[lang].get("other", texts[-1])
        numbers = _numbers(text)
        if numbers:
            nearest = min(numbers, key=lambda m: _distance(m, differs))
            return _argument(nearest, text)
    raise ValueError(f"No language of {key} tells which of its numbers it counts")


def _distance(match: re.Match, position: int) -> int:
    if match.start() <= position <= match.end():
        return 0
    return min(abs(position - match.start()), abs(position - match.end()))


def _split(key: str, lang: str, items: dict[str, str], argument: int) -> dict:
    texts = list(items.values())
    prefix = commonprefix(texts)
    suffix = commonprefix([text[::-1] for text in texts])[::-1]
    positional = False
    for text in texts:
        count = _count(text, argument)
        if count is None:
            continue
        positional = positional or bool(count.group(1))
        prefix = prefix[: count.start()]
        suffix = suffix[len(suffix) - min(len(suffix), len(text) - count.end()) :]
    specifiers = [m for m in FORMAT_SPECIFIER.finditer(prefix) if m.group(0) != "%%"]
    floor = specifiers[-1].end() if specifiers else 0
    while len(prefix) > floor and not WORD_END.match(prefix[-1]):
        prefix = prefix[:-1]
    first = next(
        (m for m in FORMAT_SPECIFIER.finditer(suffix) if m.group(0) != "%%"), None
    )
    ceiling = first.start() if first else len(suffix)
    while suffix and ceiling > 0 and not WORD_END.match(suffix[0]):
        suffix = suffix[1:]
        ceiling -= 1
    placeholder = f"%{argument}$#@{COUNT_NAME}@" if positional else f"%#@{COUNT_NAME}@"
    format_key = prefix + placeholder + suffix
    forms = {}
    for quantity, text in items.items():
        form = text[len(prefix) : len(text) - len(suffix)]
        if positional:
            form = form.replace(f"%{argument}$", "%", 1)
        if fill_plural_variable(format_key, form) != text:
            raise ValueError(
                f"{key} in {lang}: {text!r} does not split around its counted number"
            )
        forms[quantity] = form
    return {**forms, "_format_key": format_key}


def _count(text: str, argument: int) -> re.Match | None:
    return next((m for m in _numbers(text) if _argument(m, text) == argument), None)
