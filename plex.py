import requests

PLEX_TYPE_CODES = {"movie": 1, "show": 2}


class PlexClient:
    def __init__(self, url, token, timeout=60):
        self.base = url.rstrip("/")
        self.headers = {"X-Plex-Token": token, "Accept": "application/json"}
        self.timeout = timeout

    def _get(self, path, params=None):
        r = requests.get(self.base + path, headers=self.headers, params=params, timeout=self.timeout)
        r.raise_for_status()
        return r.json()["MediaContainer"]

    def identity(self):
        return self._get("/identity")

    def sections(self):
        directories = self._get("/library/sections").get("Directory", [])
        return [d for d in directories if d.get("type") in PLEX_TYPE_CODES]

    def items(self, section_key, kind):
        data = self._get(
            f"/library/sections/{section_key}/all",
            {"type": PLEX_TYPE_CODES[kind], "includeGuids": 1},
        )
        return data.get("Metadata", [])

    def history(self, page_size=1000):
        """Historique de lecture de TOUS les comptes Plex, paginé."""
        entries = []
        start = 0
        while True:
            params = {
                "sort": "viewedAt:desc",
                "X-Plex-Container-Start": start,
                "X-Plex-Container-Size": page_size,
            }
            batch = self._get("/status/sessions/history/all", params).get("Metadata", [])
            entries.extend(batch)
            if len(batch) < page_size:
                return entries
            start += page_size

    def episode_parents(self, section_key):
        """Map épisode ratingKey -> ratingKey de la série."""
        data = self._get(f"/library/sections/{section_key}/all", {"type": 4})
        return {str(ep["ratingKey"]): str(ep["grandparentRatingKey"]) for ep in data.get("Metadata", [])}

    def show_size(self, rating_key):
        """Taille totale (octets) de tous les épisodes d'une série."""
        leaves = self._get(f"/library/metadata/{rating_key}/allLeaves").get("Metadata", [])
        return sum(
            part.get("size", 0) or 0
            for ep in leaves
            for media in ep.get("Media", [])
            for part in media.get("Part", [])
        )


def summarize_history(entries, episode_parents):
    """Associe chaque film ou série à sa dernière lecture et son nombre de lectures."""
    summary = {}
    for entry in entries:
        # Un épisode est rattaché à sa série ; un film est lui-même
        rk = str(entry.get("ratingKey", ""))
        key = episode_parents.get(rk, rk) if entry.get("type") == "episode" else rk
        info = summary.setdefault(key, {"last_viewed_at": None, "plays": 0, "users": set()})
        info["plays"] += 1
        info["users"].add(f"compte Plex n°{entry.get('accountID', '?')}")
        viewed = entry.get("viewedAt")
        if viewed and (info["last_viewed_at"] is None or viewed > info["last_viewed_at"]):
            info["last_viewed_at"] = viewed
    return summary


def _tags(raw, key):
    return [t["tag"] for t in raw.get(key, []) if t.get("tag")]


def _details(raw):
    """Métadonnées Plex affichées sur la page détail."""
    media = raw.get("Media", [])
    first = media[0] if media else {}
    duration = raw.get("duration")
    return {
        "summary": raw.get("summary", ""),
        "tagline": raw.get("tagline", ""),
        "studio": raw.get("studio", ""),
        "content_rating": raw.get("contentRating", ""),
        "critic_rating": raw.get("rating"),
        "audience_rating": raw.get("audienceRating"),
        "duration_min": round(duration / 60000) if duration else None,
        "genres": _tags(raw, "Genre"),
        "directors": _tags(raw, "Director"),
        "actors": _tags(raw, "Role")[:10],
        "released": raw.get("originallyAvailableAt"),
        "updated_at": raw.get("updatedAt"),
        "seasons": raw.get("childCount"),
        "episodes": raw.get("leafCount"),
        "episodes_watched": raw.get("viewedLeafCount"),
        "resolution": first.get("videoResolution"),
        "video_codec": first.get("videoCodec"),
        "audio_codec": first.get("audioCodec"),
        "container": first.get("container"),
        "files": [p["file"] for m in media for p in m.get("Part", []) if p.get("file")],
    }


def normalize_item(raw, kind):
    size = 0
    for media in raw.get("Media", []):
        for part in media.get("Part", []):
            size += part.get("size", 0) or 0

    # Film : nombre de lectures. Série : nombre d'épisodes vus.
    plays = raw.get("viewedLeafCount", 0) if kind == "show" else raw.get("viewCount", 0)

    # Identifiant IMDb (ex. tt22202452) pour rapprocher avec Radarr/Sonarr
    imdb_id = next(
        (g["id"].split("://", 1)[1] for g in raw.get("Guid", []) if g.get("id", "").startswith("imdb://")),
        None,
    )

    return {
        "rating_key": str(raw["ratingKey"]),
        "title": raw.get("title", ""),
        "year": raw.get("year"),
        "imdb_id": imdb_id,
        "type": kind,
        "added_at": raw.get("addedAt"),
        "last_viewed_at": raw.get("lastViewedAt"),
        "plays": plays or 0,
        "size_bytes": size,
        "path": "",
        "arr_id": None,
        "deletable": False,
        **_details(raw),
    }
