"""Turkish messages."""

from zeroref.i18n.keys import MessageKey

MESSAGES = {
    MessageKey.UNUSED_MEMBER: "'{owner}' içindeki '{name}' üyesi hiç kullanılmıyor",
    MessageKey.WRITE_ONLY_MEMBER: "'{owner}' içindeki '{name}' üyesine yazılıyor ama hiç okunmuyor",
    MessageKey.UNUSED_GLOBAL: "'{name}' global değişkeni hiç kullanılmıyor",
    MessageKey.WRITE_ONLY_GLOBAL: "'{name}' global değişkenine yazılıyor ama hiç okunmuyor",
    MessageKey.UNUSED_STATIC: "'{name}' static değişkeni hiç kullanılmıyor",
    MessageKey.WRITE_ONLY_STATIC: "'{name}' static değişkenine yazılıyor ama hiç okunmuyor",
    MessageKey.WRITTEN_HERE: "'{name}' burada yazılıyor",
    MessageKey.UNKNOWN_KEEP_RULE: "zeroref:keep içinde bilinmeyen kural: '{rule}'",
    MessageKey.UNIT_NOT_PARSED: "derleme birimi ayrıştırılamadı: {reason}",
    MessageKey.DEGRADED: (
        "analiz KISITLI (DEGRADED): tam ayrıştırılamayan derleme birimi sayısı: {count}; "
        "tüm bulgular belirsiz"
    ),
    MessageKey.SUMMARY: (
        "bulgular: {total} (otomatik: {auto}, elle: {manual}, belirsiz: {uncertain})"
    ),
    MessageKey.NO_FINDINGS: "bulgu yok",
    MessageKey.BASELINE_HIDDEN: "baseline'da kayıtlı olduğu için gizlenen bulgular: {count}",
    MessageKey.REPORT_WRITTEN: "rapor yazıldı: {path}",
    MessageKey.BASELINE_WRITTEN: "baseline yazıldı: {path} (bulgu: {count})",
}
