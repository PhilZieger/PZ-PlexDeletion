import requests


class TautulliClient:
    """Client de l'API Tautulli : enregistre aussi les lectures courtes que Plex ignore."""

    def __init__(self, url, api_key, timeout=60):
        self.base = url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout

    def _cmd(self, cmd, **params):
        r = requests.get(
            f"{self.base}/api/v2",
            params={"apikey": self.api_key, "cmd": cmd, **params},
            timeout=self.timeout,
        )
        r.raise_for_status()
        body = r.json()["response"]
        if body.get("result") != "success":
            raise RuntimeError(body.get("message") or "réponse Tautulli en échec")
        return body["data"]

    def status(self):
        return self._cmd("get_tautulli_info")

    def history(self, page_size=1000):
        """Historique complet de tous les utilisateurs, paginé."""
        entries = []
        start = 0
        while True:
            data = self._cmd("get_history", start=start, length=page_size, order_column="date", order_dir="desc")
            batch = data.get("data", [])
            entries.extend(batch)
            if len(batch) < page_size:
                return entries
            start += page_size


def summarize_tautulli(entries):
    """Lectures par film (rating_key) ou série (grandparent_rating_key) avec date de dernière lecture."""
    summary = {}
    for entry in entries:
        media_type = entry.get("media_type")
        if media_type == "episode":
            key = str(entry.get("grandparent_rating_key") or "")
        elif media_type == "movie":
            key = str(entry.get("rating_key") or "")
        else:
            continue
        if not key:
            continue
        info = summary.setdefault(key, {"last_viewed_at": None, "plays": 0, "users": set()})
        info["plays"] += 1
        if entry.get("user"):
            info["users"].add(entry["user"])
        stopped = entry.get("stopped") or entry.get("date")
        if stopped and (info["last_viewed_at"] is None or stopped > info["last_viewed_at"]):
            info["last_viewed_at"] = int(stopped)
    return summary


def merge_watch(*sources):
    """Fusionne plusieurs sources de lectures : pour chaque titre, on garde le maximum
    (les deux outils enregistrent souvent les mêmes lectures, on évite de les compter deux fois)."""
    merged = {}
    for source in sources:
        for key, info in source.items():
            target = merged.setdefault(key, {"last_viewed_at": None, "plays": 0, "users": set()})
            target["plays"] = max(target["plays"], info.get("plays", 0))
            target["users"].update(info.get("users", ()))
            viewed = info.get("last_viewed_at")
            if viewed and (target["last_viewed_at"] is None or viewed > target["last_viewed_at"]):
                target["last_viewed_at"] = viewed
    return merged
