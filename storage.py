import copy
import json
import os
import threading

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("DATA_DIR", os.path.join(BASE_DIR, "data"))
os.makedirs(DATA_DIR, exist_ok=True)

_lock = threading.RLock()

DEFAULT_CONFIG = {
    "plex": {"url": "", "token": ""},
    "radarr": {"url": "", "api_key": ""},
    "sonarr": {"url": "", "api_key": ""},
    "tautulli": {"url": "", "api_key": ""},
    "qbittorrent": {"url": "", "username": "", "password": ""},
    "rules": {
        "types": ["movie", "show"],
        "min_age_days": 365,        # ajouté à Plex il y a au moins N jours
        "last_watched_days": 180,   # non vu depuis N jours (ou jamais vu)
        "max_plays": 0,             # nombre de lectures maximum (None = désactivé)
        "min_size_gb": 0,           # taille minimum en Go (0 = désactivé)
    },
    "dry_run": True,                # True = simulation, aucune suppression réelle
    "schedule": {
        "enabled": False,
        "mode": "daily",            # "daily" = à heure fixe, "interval" = toutes les N heures
        "daily_time": "08:00",
        "interval_hours": 24,
    },
    "notifications": {"discord_webhook": ""},
    "feedback": {"relay_url": ""},
}


def _path(name):
    return os.path.join(DATA_DIR, name)


def load_data(name, default):
    with _lock:
        path = _path(name)
        if not os.path.exists(path):
            return copy.deepcopy(default)
        with open(path, encoding="utf-8") as f:
            return json.load(f)


def save_data(name, data):
    with _lock:
        path = _path(name)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)


def load_config():
    stored = load_data("config.json", {})
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    for key, value in stored.items():
        if isinstance(value, dict) and isinstance(cfg.get(key), dict):
            cfg[key].update(value)
        else:
            cfg[key] = value
    return cfg


def save_config(cfg):
    save_data("config.json", cfg)


DATA_FILES = ["config.json", "candidates.json", "history.json", "exclusions.json", "schedule_state.json"]


def reset_all():
    with _lock:
        for name in DATA_FILES:
            path = _path(name)
            if os.path.exists(path):
                os.remove(path)
        save_config(copy.deepcopy(DEFAULT_CONFIG))
