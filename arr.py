import requests


class ArrClient:
    """Client pour Radarr (films) ou Sonarr (séries), API v3."""

    def __init__(self, name, url, api_key, timeout=60):
        self.name = name
        self.base = url.rstrip("/")
        self.headers = {"X-Api-Key": api_key}
        self.timeout = timeout
        self.kind = "movie" if name == "radarr" else "show"
        self.endpoint = "/api/v3/movie" if name == "radarr" else "/api/v3/series"

    def _request(self, method, path, **kwargs):
        r = requests.request(method, self.base + path, headers=self.headers, timeout=self.timeout, **kwargs)
        r.raise_for_status()
        return r

    def status(self):
        return self._request("GET", "/api/v3/system/status").json()

    def list_items(self):
        return self._request("GET", self.endpoint).json()

    def delete_item(self, arr_id, delete_files=True):
        self._request(
            "DELETE",
            f"{self.endpoint}/{arr_id}",
            params={"deleteFiles": str(delete_files).lower()},
        )

    def all_download_records(self):
        """Tous les enregistrements d'historique et de file, groupés par id d'élément (une seule passe)."""
        id_key = "movieId" if self.name == "radarr" else "seriesId"
        grouped = {}
        for path in ("/api/v3/history", "/api/v3/queue"):
            page = 1
            while True:
                r = self._request("GET", path, params={"page": page, "pageSize": 500})
                body = r.json()
                records = body.get("records", []) if isinstance(body, dict) else []
                for rec in records:
                    if rec.get(id_key):
                        grouped.setdefault(rec[id_key], []).append(rec)
                total = body.get("totalRecords", 0) if isinstance(body, dict) else 0
                if page * 500 >= total or not records:
                    break
                page += 1
        return grouped

    @staticmethod
    def hashes_and_titles(records):
        """Hashes (downloadId) et noms de release (sourceTitle) d'une liste d'enregistrements."""
        hashes = {rec["downloadId"].lower() for rec in records if rec.get("downloadId")}
        titles = {rec["sourceTitle"] for rec in records if rec.get("sourceTitle")}
        return hashes, titles

    def _download_records(self, arr_id):
        """Enregistrements d'historique et de file d'attente liés à cet élément."""
        id_key = "movieId" if self.name == "radarr" else "seriesId"
        records_out = []
        for path in ("/api/v3/history", "/api/v3/queue"):
            page = 1
            while True:
                r = self._request(
                    "GET",
                    path,
                    params={"page": page, "pageSize": 500, id_key: arr_id},
                )
                body = r.json()
                records = body.get("records", []) if isinstance(body, dict) else []
                # on filtre côté client au cas où l'API ignore le filtre
                records_out.extend(rec for rec in records if rec.get(id_key) == arr_id)
                total = body.get("totalRecords", 0) if isinstance(body, dict) else 0
                if page * 500 >= total or not records:
                    break
                page += 1
        return records_out

    def download_ids(self, arr_id):
        """Hashes des torrents grabbés par Radarr/Sonarr pour cet élément (toutes les versions)."""
        return {rec["downloadId"].lower() for rec in self._download_records(arr_id) if rec.get("downloadId")}

    def release_titles(self, arr_id):
        """Noms de release (sourceTitle) grabbés : sert à retrouver les cross-seeds, sans hash commun."""
        return {rec["sourceTitle"] for rec in self._download_records(arr_id) if rec.get("sourceTitle")}

    @staticmethod
    def size_on_disk(entry):
        if entry.get("sizeOnDisk"):  # Radarr
            return entry["sizeOnDisk"]
        if entry.get("movieFile"):
            return entry["movieFile"].get("size", 0)
        return entry.get("statistics", {}).get("sizeOnDisk", 0)  # Sonarr
