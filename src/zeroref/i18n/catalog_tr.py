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
    MessageKey.MEMBER_SUBJECT: "'{owner}' içindeki '{name}' üyesi",
    MessageKey.GLOBAL_SUBJECT: "'{name}' global değişkeni",
    MessageKey.STATIC_SUBJECT: "'{name}' static değişkeni",
    MessageKey.UNEVALUATED_INVALID: (
        "{subject} değerlendirilemedi: bildiriminde hata var (ör. türü tanınmıyor)"
    ),
    MessageKey.UNEVALUATED_LOST: (
        "{subject} değerlendirilemedi: onu kullanıyor olabilecek kodda hata var"
    ),
    MessageKey.LOST_USE_HERE: "'{name}' burada, hatalı kodda kullanılıyor olabilir",
    MessageKey.SUMMARY_UNEVALUATED: "değerlendirilemeyen: {count}",
    MessageKey.UNEVALUATED_SECTION: "Değerlendirilemeyen semboller ({count})",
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
    MessageKey.REPORT_SCOPE: "rapor kapsamı: {parts}",
    MessageKey.SCOPE_INCLUDED: "dahil: {paths}",
    MessageKey.SCOPE_EXCLUDED: "hariç: {paths}",
    MessageKey.ANALYZED_CONFIGURATION: "{project} derleme konfigürasyonu: {configuration}",
    MessageKey.NOT_ANALYZED: "analiz edilmeyen: {names}",
    MessageKey.REPORT_WRITTEN: "rapor yazıldı: {path}",
    MessageKey.BASELINE_WRITTEN: "baseline yazıldı: {path} (bulgu: {count})",
    MessageKey.REPORT_TITLE: "ZeroRef raporu",
    MessageKey.VERSION: "Sürüm",
    MessageKey.PROJECTS: "Projeler",
    MessageKey.CONFIGURATIONS: "Derleme konfigürasyonları",
    MessageKey.TRANSLATION_UNITS: "Derleme birimleri",
    MessageKey.DIAGNOSTICS_SECTION: "Hatalar ve uyarılar ({count})",
    MessageKey.FILTER_RULE: "Kural",
    MessageKey.FILTER_CONFIDENCE: "Güven",
    MessageKey.FILTER_RISK: "Risk",
    MessageKey.FILTER_FILE: "Dosya",
    MessageKey.FILTER_ALL: "tümü",
    MessageKey.SHOWN: "Gösterilen",
    MessageKey.THEME_DARK: "Koyu tema",
    MessageKey.THEME_LIGHT: "Açık tema",
    MessageKey.CERTAIN: "kesin",
    MessageKey.UNCERTAIN: "belirsiz",
    MessageKey.AUTOMATIC: "otomatik",
    MessageKey.MANUAL: "elle",
    MessageKey.WRITES: "Yazıldığı yerler",
}
