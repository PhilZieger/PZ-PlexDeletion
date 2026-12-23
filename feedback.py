import datetime

import requests

SITE_NAME = "PZ-PlexDeletion"
RELAY_URL = "https://feedback.industriegaming.fr"
TIMEOUT = 15


def send_feedback(kind, title, message, username, contact="", section="", user_agent=""):
    """Envoie un retour utilisateur au relais. Lève une exception en cas d'échec."""
    if kind not in ("bug", "suggestion"):
        raise ValueError("Type de retour invalide")
    payload = {
        "site": SITE_NAME,
        "kind": kind,
        "title": title.strip(),
        "message": message.strip(),
        "username": username.strip(),
        "contact": contact.strip(),
        "context": {"section": section[:300], "userAgent": user_agent[:1000]},
        "createdAt": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
    }
    r = requests.post(RELAY_URL + "/api/feedback", json=payload, timeout=TIMEOUT)
    if r.status_code == 202:
        return
    messages = {
        400: "données refusées par le relais",
        413: "message trop long",
        429: "trop de retours envoyés, réessayez dans une minute",
        500: "erreur interne du relais",
    }
    raise RuntimeError(messages.get(r.status_code, f"le relais a répondu {r.status_code}"))
