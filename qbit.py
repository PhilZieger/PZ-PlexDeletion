import requests


class QBitClient:
    """Client minimal pour l'API WebUI v2 de qBittorrent."""

    def __init__(self, url, username, password, timeout=30):
        self.base = url.rstrip("/")
        self.username = username
        self.password = password
        self.timeout = timeout
        self.session = requests.Session()
        # qBittorrent refuse les requêtes POST sans Referer/Origin valide
        self.session.headers["Referer"] = self.base

    def login(self):
        r = self.session.post(
            self.base + "/api/v2/auth/login",
            data={"username": self.username, "password": self.password},
            timeout=self.timeout,
        )
        r.raise_for_status()
        # qBittorrent 5.x répond 204 (sans texte) en cas de succès ; « Fails. » ou 403 en cas d'échec
        if r.text.strip() == "Fails." or not self.session.cookies:
            raise ValueError("Identifiants qBittorrent refusés")
        return self

    def version(self):
        r = self.session.get(self.base + "/api/v2/app/version", timeout=self.timeout)
        r.raise_for_status()
        return r.text.strip()

    def torrents_all(self):
        """Tous les torrents présents dans qBittorrent."""
        r = self.session.get(self.base + "/api/v2/torrents/info", timeout=self.timeout)
        r.raise_for_status()
        return r.json()

    def torrents_info(self, hashes):
        """Renvoie les torrents existants parmi la liste de hashes."""
        if not hashes:
            return []
        r = self.session.get(
            self.base + "/api/v2/torrents/info",
            params={"hashes": "|".join(hashes)},
            timeout=self.timeout,
        )
        r.raise_for_status()
        return r.json()

    def delete(self, hashes, delete_files=True):
        if not hashes:
            return
        r = self.session.post(
            self.base + "/api/v2/torrents/delete",
            data={"hashes": "|".join(hashes), "deleteFiles": str(delete_files).lower()},
            timeout=self.timeout,
        )
        r.raise_for_status()
