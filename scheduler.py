import threading
import time
from datetime import datetime, timedelta

import requests

import service
import storage

CHECK_SECONDS = 30
MAX_LISTED = 25

_thread = None


def _state():
    return storage.load_data("schedule_state.json", {"last_run": None, "last_error": None, "last_new": 0})


def is_due(sched, last_run, now=None):
    """Indique si un scan planifié doit tourner maintenant."""
    now = now or datetime.now()
    last = datetime.fromtimestamp(last_run) if last_run else None
    if sched.get("mode") == "interval":
        hours = max(1, int(sched.get("interval_hours") or 24))
        return last is None or now - last >= timedelta(hours=hours)
    hour, minute = (sched.get("daily_time") or "08:00").split(":")
    slot = now.replace(hour=int(hour), minute=int(minute), second=0, microsecond=0)
    return now >= slot and (last is None or last < slot)


def send_discord(webhook, text):
    # Discord limite le contenu d'un message à 2000 caractères
    r = requests.post(webhook, json={"content": text[:1900]}, timeout=15)
    r.raise_for_status()


def run_scheduled_scan(cfg):
    """Lance une analyse et notifie les nouveaux candidats. Ne supprime jamais rien."""
    previous = {i["rating_key"] for i in storage.load_data("candidates.json", {"items": []}).get("items", [])}
    state = _state()
    try:
        result = service.scan(cfg)
        new_items = [i for i in result["items"] if i["rating_key"] not in previous]
        state.update(last_error=None, last_new=len(new_items))
        webhook = cfg.get("notifications", {}).get("discord_webhook", "").strip()
        if new_items and webhook:
            lines = [f"- {i['title']} ({i.get('year', '')})" for i in new_items[:MAX_LISTED]]
            text = f"**{len(new_items)} nouveau(x) candidat(s) à la suppression**\n" + "\n".join(lines)
            if len(new_items) > MAX_LISTED:
                text += f"\n… et {len(new_items) - MAX_LISTED} autre(s)"
            send_discord(webhook, text)
    except Exception as exc:
        state["last_error"] = str(exc)
    state["last_run"] = time.time()
    storage.save_data("schedule_state.json", state)


def _loop():
    while True:
        try:
            cfg = storage.load_config()
            sched = cfg.get("schedule", {})
            if sched.get("enabled") and is_due(sched, _state().get("last_run")):
                run_scheduled_scan(cfg)
        except Exception:
            # Erreur de configuration ou de sauvegarde : on réessaie au prochain cycle
            pass
        time.sleep(CHECK_SECONDS)


def start():
    global _thread
    if _thread is None:
        _thread = threading.Thread(target=_loop, daemon=True, name="scheduler")
        _thread.start()
