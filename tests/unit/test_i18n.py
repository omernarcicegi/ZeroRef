import string

import pytest

from zeroref.i18n import CATALOGS, MessageKey, translate
from zeroref.model import Language


def placeholders(message: str) -> set[str]:
    return {field for _, field, _, _ in string.Formatter().parse(message) if field is not None}


@pytest.mark.parametrize("lang", list(Language))
def test_every_language_has_a_message_for_every_key(lang: Language) -> None:
    assert set(CATALOGS[lang]) == set(MessageKey)


@pytest.mark.parametrize("lang", list(Language))
def test_no_message_is_blank(lang: Language) -> None:
    assert [key for key, message in CATALOGS[lang].items() if not message.strip()] == []


@pytest.mark.parametrize("key", list(MessageKey))
def test_translations_take_the_same_placeholders(key: MessageKey) -> None:
    assert placeholders(CATALOGS[Language.TR][key]) == placeholders(CATALOGS[Language.EN][key])


def test_translate_fills_in_the_placeholders() -> None:
    message = translate(MessageKey.UNUSED_MEMBER, Language.EN, name="b", owner="myType_t")

    assert message == "member 'b' of 'myType_t' is never used"


def test_translate_returns_turkish_text() -> None:
    message = translate(MessageKey.WRITE_ONLY_MEMBER, Language.TR, name="b", owner="myType_t")

    assert message == "'myType_t' içindeki 'b' üyesine yazılıyor ama hiç okunmuyor"


def test_translate_accepts_numbers() -> None:
    assert translate(MessageKey.BASELINE_HIDDEN, Language.EN, count=3).endswith("3")


def test_translate_rejects_a_missing_placeholder() -> None:
    with pytest.raises(KeyError):
        translate(MessageKey.UNUSED_MEMBER, Language.EN, name="b")
