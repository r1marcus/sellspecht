# SPDX-License-Identifier: AGPL-3.0-or-later
"""Alle LinkedIn-Selektoren und UI-Texte an einer Stelle. LinkedIn ändert die Oberfläche oft –
wenn etwas bricht, hier anpassen. Oberfläche wird auf Deutsch angenommen (Englisch als Alternative).

Erfahrungswerte (Stand 2026):
- Der „Vernetzen“-Knopf im Profil ist nur ein Link auf die Preload-URL; direkt dorthin navigieren.
- Selektoren immer an den Namen der Zielperson binden (Seitenleiste „Ähnliche Personen“ hat eigene Knöpfe).
- Ausstehend-Status nach einem Neuladen im obersten Profilabschnitt prüfen, nicht an einem Knopf.
- Nachrichten nur an verbundene Kontakte: ohne `.msg-form` gibt es kein Textfeld.
"""

import re

BASE = "https://www.linkedin.com"
FEED_URL = f"{BASE}/feed/"
LOGIN_URL = f"{BASE}/login"
PRELOAD_INVITE_URL = BASE + "/preload/custom-invite/?vanityName={slug}"
PROFILE_URL = BASE + "/in/{slug}/"
CONNECTIONS_URL = f"{BASE}/mynetwork/invite-connect/connections/"

# Sicherheitsprüfungen: bei Treffer sofort abbrechen, nie umgehen
CHECKPOINT_URL_PARTS = ("/checkpoint", "/uas/login", "/login", "/authwall", "captcha", "/challenge")
CAPTCHA = "iframe[src*='captcha'], #captcha-internal, [data-test-id='captcha'], form#challenge"

# Einladung
INVITE_DIALOG = "[role='dialog']"
INVITE_DIALOG_NAME = "[role='dialog'] strong"
INVITE_EMAIL_GATE = "[role='dialog'] input[type='email']"
SEND_WITHOUT_NOTE = re.compile(r"^(Ohne Notiz senden|Send without a note)$")
TOP_CARD = "main section"
PENDING = re.compile(r"Ausstehend|Pending", re.IGNORECASE)

# Nachrichten
COMPOSE_LINK = "main a[href*='messaging/compose']"
MSG_FORM = ".msg-form"
MSG_TEXTBOX = "div.msg-form__contenteditable[contenteditable]"
MSG_SEND_BUTTON = "button.msg-form__send-button"
PAGE_TEXT = "body"
# Absendernamen der Nachrichtengruppen im Verlauf (Reply-Check vor jedem Senden)
MSG_SENDER_NAMES = ".msg-s-message-group__name, .msg-s-message-group__profile-link"

# Verbindungen
CONNECTION_LINKS = "main a[href*='/in/']"
