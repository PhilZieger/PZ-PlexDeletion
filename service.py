import re
import time

import storage
from arr import ArrClient
from plex import PlexClient, normalize_item, summarize_history
from qbit import QBitClient
from rules import explain
from tautulli import TautulliClient, merge_watch, summarize_tautulli


def _norm_title(title):
    return re.sub(r"[^a-z0-9]", "", (title or "").lower())


def _arr_clients(cfg):
    """Renvoie {'movie': ArrClient(radarr), 'show': ArrClient(sonarr)} selon la config."""
    clients = {}
    if cfg["radarr"]["url"] and cfg["radarr"]["api_key"]:
        clients["movie"] = ArrClient("radarr", cfg["radarr"]["url"], cfg["radarr"]["api_key"])
    if cfg["sonarr"]["url"] and cfg["sonarr"]["api_key"]:
        clients["show"] = ArrClient("sonarr", cfg["sonarr"]["url"], cfg["sonarr"]["api_key"])
    return clients


def _arr_details(entry, source):
    """Infos Radarr/Sonarr affichées sur la page détail."""
    stats = entry.get("statistics") or {}
    movie_file = entry.get("movieFile") or {}
    quality = ((movie_file.get("quality") or {}).get("quality") or {}).get("name")
    return {
        "source": source,
        "monitored": entry.get("monitored"),
        "status": entry.get("status"),
        "quality": quality,
        "network": entry.get("network"),
        "episodes_on_disk": stats.get("episodeFileCount"),
        "episodes_total": stats.get("episodeCount"),
    }


def _plex(cfg):
    if not cfg["plex"]["url"] or not cfg["plex"]["token"]:
        raise ValueError("Plex n'est pas configuré")
    return PlexClient(cfg["plex"]["url"], cfg["plex"]["token"])


def _build_arr_index(cfg, errors):
    """Index Radarr/Sonarr : par IMDb (fiable) puis par (titre normalisé, année) en secours."""
    arr_index = {}
    for kind, client in _arr_clients(cfg).items():
        arr_index[kind] = {"imdb": {}, "title": {}}
        try:
            for entry in client.list_items():
                info = {
                    "id": entry["id"],
                    "size": ArrClient.size_on_disk(entry),
                    "path": entry.get("path", ""),
                    "details": _arr_details(entry, client.name.capitalize()),
                }
                if entry.get("imdbId"):
                    arr_index[kind]["imdb"][entry["imdbId"]] = info
                key = (_norm_title(entry.get("title")), entry.get("year"))
                arr_index[kind]["title"][key] = info
        except Exception as exc:
            errors.append(f"{client.name} : {exc}")
    return arr_index


def _find_arr(index, item):
    arr_entry = None
    if item["imdb_id"]:
        arr_entry = index.get("imdb", {}).get(item["imdb_id"])
    if not arr_entry:
        arr_entry = index.get("title", {}).get((_norm_title(item["title"]), item["year"]))
    return arr_entry


def scan(cfg=None):
    cfg = cfg or storage.load_config()
    plex = _plex(cfg)
    excluded = {e["rating_key"] for e in storage.load_data("exclusions.json", [])}
    errors = []

    arr_index = _build_arr_index(cfg, errors)

    # Lectures de tous les comptes Plex (films et épisodes rattachés à leur série)
    parents = {}
    for section in plex.sections():
        if section["type"] == "show":
            parents.update(plex.episode_parents(section["key"]))
    sources = [summarize_history(plex.history(), parents)]

    # Tautulli enregistre aussi les lectures courtes que Plex ignore
    if cfg["tautulli"]["url"] and cfg["tautulli"]["api_key"]:
        try:
            tautulli = TautulliClient(cfg["tautulli"]["url"], cfg["tautulli"]["api_key"])
            sources.append(summarize_tautulli(tautulli.history()))
        except Exception as exc:
            errors.append(f"Tautulli : {exc}")
    watch = merge_watch(*sources)

    items = []
    warnings = []
    for section in plex.sections():
        kind = "movie" if section["type"] == "movie" else "show"
        for raw in plex.items(section["key"], kind):
            item = normalize_item(raw, kind)
            if item["rating_key"] in excluded:
                continue
            info = watch.get(item["rating_key"], {})
            item["last_viewed_at"] = info.get("last_viewed_at")
            item["plays"] = info.get("plays", 0)
            item["users"] = sorted(info.get("users", ()))

            arr_entry = _find_arr(arr_index.get(kind, {}), item)
            if arr_entry:
                item.update(
                    arr_id=arr_entry["id"],
                    deletable=True,
                    path=arr_entry["path"],
                    arr=arr_entry["details"],
                )
                if arr_entry["size"]:
                    item["size_bytes"] = arr_entry["size"]

            # La taille d'une série se calcule via Plex : seulement si les autres règles passent,
            # sinon la règle "Taille minimum" l'éliminerait avant ce calcul
            other_rules = {**cfg["rules"], "min_size_gb": 0}
            if not item["size_bytes"] and kind == "show" and all(c["ok"] for c in explain(item, other_rules)):
                try:
                    item["size_bytes"] = plex.show_size(item["rating_key"])
                except Exception as exc:
                    errors.append(f"Plex (taille) {item['title']} : {exc}")

            conditions = explain(item, cfg["rules"])
            if all(c["ok"] for c in conditions):
                item["conditions"] = conditions
                # Taille inconnue (0) : listé quand même, signalé dans l'interface
                items.append(item)
                if not item["size_bytes"]:
                    warnings.append(item)

    items.sort(key=lambda i: i["size_bytes"], reverse=True)
    # Vérification sans torrent qBittorrent, lancée à chaque analyse (manuelle ou planifiée)
    try:
        missing_torrents(cfg)
    except Exception as exc:
        errors.append(f"Vérification sans torrent : {exc}")
    result = {
        "scanned_at": time.time(),
        "rules": cfg["rules"],
        "items": items,
        "warnings": warnings,
        "errors": errors,
    }
    storage.save_data("candidates.json", result)
    return result


def _load_candidates():
    return storage.load_data("candidates.json", {"scanned_at": None, "items": [], "warnings": [], "errors": []})


def exclude_item(rating_key, reason=""):
    data = _load_candidates()
    item = next((i for i in data["items"] if i["rating_key"] == rating_key), None)
    if not item:
        raise ValueError("Élément introuvable, relancez l'analyse")

    exclusions = storage.load_data("exclusions.json", [])
    exclusions.append({
        "rating_key": item["rating_key"],
        "title": item["title"],
        "year": item["year"],
        "type": item["type"],
        "reason": reason,
        "added_at": time.time(),
    })
    storage.save_data("exclusions.json", exclusions)

    data["items"] = [i for i in data["items"] if i["rating_key"] != rating_key]
    storage.save_data("candidates.json", data)


def remove_exclusion(rating_key):
    exclusions = [e for e in storage.load_data("exclusions.json", []) if e["rating_key"] != rating_key]
    storage.save_data("exclusions.json", exclusions)


def _norm(text):
    # Les cross-seeds ont souvent une extension (.mkv) absente du nom de release Arr
    text = re.sub(r"\.(mkv|mp4|avi|m4v|ts)$", "", (text or "").strip(), flags=re.IGNORECASE)
    return re.sub(r"[^a-z0-9]", "", text.lower())


def linked_torrents(cfg, item):
    """Torrents qBittorrent liés à l'élément : hashes grabbés par Radarr/Sonarr + cross-seeds.

    Les cross-seeds n'ont pas de downloadId dans l'historique Arr ; on les retrouve par nom de release.
    Renvoie une liste de dicts qBittorrent, avec la clé 'cross_seed' (True si trouvé par nom seulement).
    """
    qb_cfg = cfg["qbittorrent"]
    client = _arr_clients(cfg).get(item["type"])
    hashes = client.download_ids(item["arr_id"])
    titles = {_norm(t) for t in client.release_titles(item["arr_id"]) if _norm(t) and not t.startswith("/")}
    if not hashes and not titles:
        return []
    qb = QBitClient(qb_cfg["url"], qb_cfg["username"], qb_cfg["password"]).login()
    found = []
    for t in qb.torrents_all():
        by_hash = t["hash"].lower() in hashes
        by_name = _norm(t.get("name")) in titles
        if by_hash or by_name:
            t["cross_seed"] = not by_hash
            found.append(t)
    return found


def item_torrents(item):
    """Renvoie la liste détaillée des torrents qBittorrent liés à l'élément. Renvoie (liste, erreur)."""
    cfg = storage.load_config()
    qb_cfg = cfg["qbittorrent"]
    if not (qb_cfg["url"] and qb_cfg["username"]):
        return [], "qBittorrent non configuré"
    if not item.get("deletable"):
        return [], "Élément non géré par Radarr/Sonarr"
    try:
        torrents = linked_torrents(cfg, item)
    except Exception as exc:
        return [], str(exc)
    torrents.sort(key=lambda t: t.get("added_on", 0))
    return [
        {
            "name": t.get("name"),
            "hash": t.get("hash"),
            "state": t.get("state"),
            "size_bytes": t.get("size"),
            "progress": round((t.get("progress") or 0) * 100, 1),
            "ratio": round(t.get("ratio") or 0, 2),
            "cross_seed": t.get("cross_seed", False),
            "save_path": t.get("save_path"),
            "added_on": t.get("added_on"),
        }
        for t in torrents
    ], None


def missing_torrents(cfg=None):
    """Films/séries Plex gérés par Radarr/Sonarr sans aucun torrent dans qBittorrent. Renvoie le résultat enregistré."""
    cfg = cfg or storage.load_config()
    qb_cfg = cfg["qbittorrent"]
    if not (qb_cfg["url"] and qb_cfg["username"]):
        raise ValueError("qBittorrent n'est pas configuré")
    plex = _plex(cfg)
    clients = _arr_clients(cfg)
    if not clients:
        raise ValueError("Radarr/Sonarr n'est pas configuré")

    errors = []
    arr_index = _build_arr_index(cfg, errors)
    qb = QBitClient(qb_cfg["url"], qb_cfg["username"], qb_cfg["password"]).login()
    torrents = qb.torrents_all()

    # Un seul chargement de l'historique/file Arr par client, puis recherche par élément
    grouped = {}
    for kind, client in clients.items():
        try:
            grouped[kind] = client.all_download_records()
        except Exception as exc:
            errors.append(f"{client.name} (historique) : {exc}")
            grouped[kind] = {}

    missing, unmanaged, total = [], 0, 0
    for section in plex.sections():
        kind = "movie" if section["type"] == "movie" else "show"
        for raw in plex.items(section["key"], kind):
            item = normalize_item(raw, kind)
            total += 1
            arr_entry = _find_arr(arr_index.get(kind, {}), item)
            if not arr_entry:
                unmanaged += 1
                size = item.get("size_bytes", 0)
                if kind == "show" and not size:
                    try:
                        size = plex.show_size(item["rating_key"])
                    except Exception as exc:
                        errors.append(f"Plex (taille) {item['title']} : {exc}")
                # Sans Radarr/Sonarr, on repère le torrent par son nom (titre + année)
                title = _norm(item["title"])
                year = str(item["year"] or "")
                linked_unmanaged = any(
                    title and title in _norm(t.get("name")) and (not year or year in t.get("name", ""))
                    for t in torrents
                )
                if linked_unmanaged:
                    continue
                missing.append({
                    "rating_key": item["rating_key"],
                    "title": item["title"],
                    "year": item["year"],
                    "type": kind,
                    "size_bytes": size,
                    "path": "",
                    "managed": False,
                })
                continue
            hashes, titles = ArrClient.hashes_and_titles(grouped.get(kind, {}).get(arr_entry["id"], []))
            titles = {_norm(t) for t in titles if _norm(t) and not t.startswith("/")}
            linked = any(t["hash"].lower() in hashes or _norm(t.get("name")) in titles for t in torrents)
            if not linked:
                missing.append({
                    "rating_key": item["rating_key"],
                    "title": item["title"],
                    "year": item["year"],
                    "type": kind,
                    "size_bytes": arr_entry["size"],
                    "path": arr_entry["path"],
                    "managed": True,
                })

    missing.sort(key=lambda i: i["title"].lower())
    result = {
        "checked_at": time.time(),
        "total": total,
        "unmanaged": unmanaged,
        "items": missing,
        "errors": errors,
    }
    storage.save_data("missing_torrents.json", result)
    return result


def delete_item(rating_key):
    """Supprime (ou simule) un élément, ainsi que ses torrents qBittorrent. Renvoie (mode, message)."""
    cfg = storage.load_config()
    data = _load_candidates()
    item = next((i for i in data["items"] if i["rating_key"] == rating_key), None)
    if not item:
        raise ValueError("Élément introuvable, relancez l'analyse")
    if not item["deletable"]:
        raise ValueError(f"« {item['title']} » n'est pas géré par Radarr/Sonarr, suppression impossible")

    mode = "simulation" if cfg["dry_run"] else "supprimé"
    qb_cfg = cfg["qbittorrent"]
    use_qbit = bool(qb_cfg["url"] and qb_cfg["username"])
    client = _arr_clients(cfg).get(item["type"])
    if not client:
        raise ValueError("Radarr/Sonarr n'est pas configuré")

    # Téléchargements Arr : torrent + fichiers. Cross-seeds : torrent seul (les fichiers sont partagés).
    release_hashes, cross_hashes, torrent_names = [], [], []
    qbit_error = None
    if use_qbit:
        # Récupérés AVANT la suppression : Radarr/Sonarr effacent leur historique avec l'élément
        try:
            found = linked_torrents(cfg, item)
            release_hashes = [t["hash"] for t in found if not t["cross_seed"]]
            cross_hashes = [t["hash"] for t in found if t["cross_seed"]]
            torrent_names = [t["name"] for t in found]
        except Exception as exc:
            qbit_error = f"qBittorrent : {exc}"

    if not cfg["dry_run"]:
        client.delete_item(item["arr_id"], delete_files=True)
        data["items"] = [i for i in data["items"] if i["rating_key"] != rating_key]
        storage.save_data("candidates.json", data)
        if release_hashes or cross_hashes:
            try:
                qb = QBitClient(qb_cfg["url"], qb_cfg["username"], qb_cfg["password"]).login()
                qb.delete(release_hashes, delete_files=True)
                qb.delete(cross_hashes, delete_files=False)
            except Exception as exc:
                qbit_error = f"qBittorrent : {exc}"

    history = storage.load_data("history.json", [])
    history.insert(0, {
        "date": time.time(),
        "title": item["title"],
        "year": item["year"],
        "type": item["type"],
        "size_bytes": item["size_bytes"],
        "mode": mode,
        "torrents": torrent_names,
    })
    storage.save_data("history.json", history)

    message = f"{len(torrent_names)} torrent(s) qBittorrent " + ("trouvé(s)" if cfg["dry_run"] else "supprimé(s)")
    if qbit_error:
        message += f" — {qbit_error}"
    return mode, message


def test_connections(cfg):
    """Teste Plex, Radarr, Sonarr, Tautulli et qBittorrent. Renvoie [(nom, ok, message)]."""
    results = []
    try:
        _plex(cfg).identity()
        results.append(("Plex", True, "connexion OK"))
    except Exception as exc:
        results.append(("Plex", False, str(exc)))

    for name, url, key in (
        ("Radarr", cfg["radarr"]["url"], cfg["radarr"]["api_key"]),
        ("Sonarr", cfg["sonarr"]["url"], cfg["sonarr"]["api_key"]),
    ):
        if not url or not key:
            results.append((name, False, "non configuré"))
            continue
        try:
            version = ArrClient(name.lower(), url, key).status().get("version")
            results.append((name, True, f"connexion OK (v{version})"))
        except Exception as exc:
            results.append((name, False, str(exc)))

    tautulli = cfg["tautulli"]
    if not tautulli["url"] or not tautulli["api_key"]:
        results.append(("Tautulli", False, "non configuré"))
    else:
        try:
            TautulliClient(tautulli["url"], tautulli["api_key"]).status()
            results.append(("Tautulli", True, "connexion OK"))
        except Exception as exc:
            results.append(("Tautulli", False, str(exc)))

    qb = cfg["qbittorrent"]
    if not qb["url"] or not qb["username"]:
        results.append(("qBittorrent", False, "non configuré"))
    else:
        try:
            version = QBitClient(qb["url"], qb["username"], qb["password"]).login().version()
            results.append(("qBittorrent", True, f"connexion OK ({version})"))
        except Exception as exc:
            results.append(("qBittorrent", False, str(exc)))
    return results
