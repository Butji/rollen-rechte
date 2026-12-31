"""Konstanten für Rollen & Rechte."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "rollen_rechte"
NAME: Final = "Rollen & Rechte"
VERSION: Final = "0.2.1"
# Monatsversion von HA, mit der alle Schutzschichten geprüft sind.
GEPRUEFT_MIT: Final = "2026.12"

SEITE: Final = "rollen-rechte"
SPEICHER: Final = "rollen_rechte"
SPEICHER_VERSION: Final = 1

GRUPPE_VORSATZ: Final = "rollen-rechte-"
GRUPPE_GESPERRT: Final = "rollen-rechte-gesperrt"

# Gruppen, nach denen die Rollenliste gegliedert ist. Nur Ordnung, ohne Einfluss
# auf die Rechte; in der Oberfläche umbenennbar und löschbar.
ROLLENGRUPPEN_VORGABE: Final = ("Fahrzeuge", "Personen", "Funktionen")

LESEN: Final = "lesen"
BEDIENEN: Final = "bedienen"
SPERREN: Final = "sperren"

MODUS_TEST: Final = "test"
MODUS_AKTIV: Final = "aktiv"

NETZ_LOKAL: Final = "lokal"
NETZ_TAILSCALE: Final = "tailscale"
NETZ_INTERNET: Final = "internet"
NETZE: Final = (NETZ_LOKAL, NETZ_TAILSCALE, NETZ_INTERNET)

SIGNAL_NEU: Final = f"{DOMAIN}_neu"

# Bereiche, aus denen Entitäten kommen können. Nur Treffer mit einem dieser
# Vorsätze gelten als Entität, sonst wäre in Skripten jedes "a.b" eine.
ENTITAETS_DOMAINS: Final = frozenset({
    "ai_task", "air_quality", "alarm_control_panel", "assist_satellite", "automation",
    "binary_sensor", "button", "calendar", "camera", "climate", "conversation", "counter",
    "cover", "date", "datetime", "device_tracker", "event", "fan", "geo_location", "group",
    "humidifier", "image", "input_boolean", "input_button", "input_datetime", "input_number",
    "input_select", "input_text", "lawn_mower", "light", "lock", "media_player", "notify",
    "number", "person", "plant", "proximity", "remote", "scene", "schedule", "script",
    "select", "sensor", "siren", "stt", "sun", "switch", "tag", "text", "time", "timer",
    "todo", "tts", "update", "vacuum", "valve", "wake_word", "water_heater", "weather", "zone",
})  # fmt: skip

# Bei diesen Bereichen lässt sich über Karte oder Detailfenster etwas auslösen.
BEDIENBAR: Final = frozenset({
    "alarm_control_panel", "automation", "button", "climate", "counter", "cover", "date",
    "datetime", "fan", "group", "humidifier", "input_boolean", "input_button",
    "input_datetime", "input_number", "input_select", "input_text", "lawn_mower", "light",
    "lock", "media_player", "number", "remote", "scene", "script", "select", "siren",
    "switch", "text", "time", "timer", "todo", "update", "vacuum", "valve", "water_heater",
})  # fmt: skip

# Hier reicht ein Detailfenster nicht. Bedienen gibt es nur, wenn das Dashboard
# ausdrücklich einen Knopf dafür hat.
KRITISCH: Final = frozenset({
    "alarm_control_panel", "automation", "cover", "lock", "siren", "update", "valve",
})  # fmt: skip

# Aktionen, die beliebigen Schaden anrichten können, wenn der Aufrufer die
# Daten selbst bestimmt. Nie automatisch frei, nur mit den Daten aus dem Dashboard.
HEIKLE_DOMAINS: Final = frozenset({
    "backup", "browser_mod", "config", "hassio", "homeassistant", "mqtt", "pyscript",
    "python_script", "recorder", "rest_command", "shell_command", "system_log",
})  # fmt: skip
HEIKLE_AKTIONEN: Final = frozenset({"scene.apply", "scene.create", "scene.delete"})

# Darüber meldet die Oberfläche eigene Fehler ins HA-Protokoll.
AKTIONEN_FREI: Final = frozenset({"system_log.write"})

# --- WebSocket ---------------------------------------------------------------

# Ohne Bezug zu einzelnen Entitäten, oder HA filtert selbst nach Leserecht.
WS_FREI: Final = frozenset({
    "ping", "supported_features", "unsubscribe_events", "slugify",
    "get_config", "get_services", "get_states", "subscribe_entities", "subscribe_events",
    "auth/current_user", "brands/access_token", "map_tiles/access_token",
    "config/area_registry/list", "config/floor_registry/list", "config/label_registry/list",
    "config/category_registry/list", "config/entity_registry/settings/get",
    "frontend/get_icons", "frontend/get_themes", "frontend/get_translations",
    "frontend/get_version", "frontend/subscribe_extra_js", "frontend/set_user_data",
    "history/history_during_period", "history/stream",
    "integration/wait", "integration/setup_info", "labs/subscribe",
    "lovelace/info", "lovelace/resources", "lovelace/resources/list",
    "mobile_app/push_notification_channel", "mobile_app/push_notification_confirm",
    "number/device_class_convertible_units", "sensor/device_class_convertible_units",
    "sensor/numeric_device_classes", "weather/convertible_units",
    "recorder/info", "web_rtc/ice_servers", "network/url",
    "subscribe_bootstrap_integrations", "subscribe_bootstrap_progress",
})  # fmt: skip

# Meldungen der Glocke. Je Rolle abschaltbar.
WS_GLOCKE: Final = frozenset({"persistent_notification/subscribe", "persistent_notification/get"})

# Betreffen genau eine Entität (Feld entity_id).
WS_ENTITAET: Final = {
    "calendar/event/create": BEDIENEN,
    "calendar/event/delete": BEDIENEN,
    "calendar/event/subscribe": LESEN,
    "calendar/event/update": BEDIENEN,
    "camera/capabilities": LESEN,
    "camera/get_prefs": LESEN,
    "camera/stream": LESEN,
    "camera/webrtc/candidate": LESEN,
    "camera/webrtc/get_client_config": LESEN,
    "camera/webrtc/offer": LESEN,
    "config/entity_registry/get": LESEN,
    "image/subscribe": LESEN,
    "media_player/browse_media": BEDIENEN,
    "media_player/search_media": BEDIENEN,
    "timer_list/item/list": LESEN,
    "timer_list/item/subscribe": LESEN,
    "todo/item/list": LESEN,
    "todo/item/move": BEDIENEN,
    "todo/item/subscribe": LESEN,
    "weather/subscribe_forecast": LESEN,
}

# Werden im Wächter einzeln behandelt.
WS_BESONDERS: Final = frozenset({
    "auth/sign_path", "call_service", "config/device_registry/list",
    "config/entity_registry/get_entries", "config/entity_registry/list",
    "config/entity_registry/list_for_display", "entity/source", "frontend/get_system_data",
    "frontend/get_user_data", "frontend/subscribe_system_data", "frontend/subscribe_user_data",
    "get_panels", "logbook/event_stream", "logbook/get_events", "lovelace/config",
    "lovelace/dashboards/list", "media_source/browse_media", "media_source/resolve_media",
    "person/list", "recorder/get_statistics_metadata", "recorder/list_statistic_ids",
    "recorder/statistic_during_period", "recorder/statistics_during_period", "render_template",
    "subscribe_condition",
})  # fmt: skip

# Fragt die Oberfläche von sich aus ab. Ablehnen stört nicht und gehört
# deshalb nicht ins Protokoll.
WS_STILL: Final = frozenset({
    "repairs/list_issues", "config_entries/get", "config_entries/subscribe", "assist_pipeline/pipeline/list",
    "assist_pipeline/language/list", "conversation/agent/list", "conversation/prepare",
    "search/related", "manifest/list", "manifest/get", "energy/get_prefs", "energy/info",
    "usage_prediction/common_control", "lovelace/dashboards/subscribe",
    "lovelace/resources/subscribe", "condition_platforms/subscribe",
    "trigger_platforms/subscribe", "ai_task/preferences/get", "hardware/info",
    "tag/list", "zone/list", "zone/subscribe", "person/subscribe",
    "assist_pipeline/pipeline/subscribe", "application_credentials/config",
    "config/device_registry/list_composite_splits", "config/device_registry/list_linked_devices",
})  # fmt: skip

SYSTEMDATEN_FREI: Final = frozenset({"core", "home", "labs", "sidebar", "theme"})
IMMER_SEITEN: Final = frozenset({"profile", "notfound", "_my_redirect"})

# --- HTTP ----------------------------------------------------------------------

# Muster gelten für den ganzen Pfad.
HTTP_FREI: Final = (
    ("GET", r"/api/"),
    ("GET", r"/api/config"),
    ("GET", r"/api/core/state"),
    ("GET", r"/api/components"),
    ("GET", r"/api/services"),
    ("GET", r"/api/states(/[^/]+)?"),  # HA filtert selbst nach Leserecht
    ("GET", r"/api/history/period(/.*)?"),  # HA filtert selbst nach Leserecht
    ("GET", r"/api/brands/.+"),
    ("GET", r"/api/map_tiles/.+"),
    ("GET", r"/api/image/serve/.+"),
    ("GET", r"/api/hls/.+"),
    ("GET", r"/api/tts_proxy/.+"),
    ("GET", r"/api/onboarding.*"),
    ("GET", r"/api/websocket"),
    ("POST", r"/api/mobile_app/registrations"),
    ("POST", r"/api/services/[^/]+/[^/]+"),  # prüft der Wächter beim Aufruf
    ("*", r"/api/webhook/.+"),
)
HTTP_ENTITAET: Final = (
    r"/api/camera_proxy/(?P<eid>[^/]+)",
    r"/api/camera_proxy_stream/(?P<eid>[^/]+)",
    r"/api/image_proxy/(?P<eid>[^/]+)",
    r"/api/image_proxy_stream/(?P<eid>[^/]+)",
    r"/api/media_player_proxy/(?P<eid>[^/]+)(/.*)?",
    r"/api/calendars/(?P<eid>[^/]+)",
)

PROTOKOLL_MAX: Final = 300
