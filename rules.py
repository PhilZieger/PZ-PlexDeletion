import time

DAY = 86400
GB = 1024 ** 3


def explain(item, rules, now=None):
    """Détaille chaque condition activée : renvoie [{label, ok, detail}]."""
    now = now or time.time()
    checks = []

    types = rules.get("types") or []
    kind = "Film" if item["type"] == "movie" else "Série"
    checks.append({
        "label": "Type",
        "ok": item["type"] in types,
        "detail": f"{kind} accepté" if item["type"] in types else f"{kind} non coché dans les règles",
    })

    min_age = rules.get("min_age_days") or 0
    if min_age > 0:
        added = item.get("added_at")
        days = int((now - added) // DAY) if added else None
        checks.append({
            "label": "Ajouté depuis",
            "ok": days is not None and days >= min_age,
            "detail": f"{days} j (minimum {min_age} j)" if days is not None else "date d'ajout inconnue",
        })

    last_watched = rules.get("last_watched_days") or 0
    if last_watched > 0:
        viewed = item.get("last_viewed_at")
        if not viewed:
            checks.append({"label": "Sans lecture depuis", "ok": True, "detail": "jamais regardé"})
        else:
            days = int((now - viewed) // DAY)
            checks.append({
                "label": "Sans lecture depuis",
                "ok": days >= last_watched,
                "detail": f"dernière lecture il y a {days} j (minimum {last_watched} j)",
            })

    max_plays = rules.get("max_plays")
    if max_plays is not None:
        plays = item.get("plays", 0)
        checks.append({
            "label": "Nombre de lectures",
            "ok": plays <= max_plays,
            "detail": f"{plays} (maximum {max_plays})",
        })

    min_size = rules.get("min_size_gb") or 0
    if min_size > 0:
        size = item.get("size_bytes", 0)
        checks.append({
            "label": "Taille minimum",
            "ok": size >= min_size * GB,
            "detail": f"{size / GB:.1f} Go (minimum {min_size} Go)",
        })

    return checks


def matches(item, rules, now=None):
    """Renvoie True si l'élément correspond à TOUTES les conditions activées."""
    return all(c["ok"] for c in explain(item, rules, now))
