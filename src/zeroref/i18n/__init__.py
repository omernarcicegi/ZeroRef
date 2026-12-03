"""Messages in the languages that ZeroRef speaks. Rule ids are never translated."""

from collections.abc import Mapping

from zeroref.i18n import catalog_en, catalog_tr
from zeroref.i18n.keys import MessageKey
from zeroref.model import Language

CATALOGS: Mapping[Language, Mapping[MessageKey, str]] = {
    Language.EN: catalog_en.MESSAGES,
    Language.TR: catalog_tr.MESSAGES,
}

__all__ = ["CATALOGS", "MessageKey", "translate"]


def translate(key: MessageKey, lang: Language, **params: str | int) -> str:
    return CATALOGS[lang][key].format(**params)
