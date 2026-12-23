import os
import secrets
import time
from datetime import datetime, timedelta

from flask import Flask, Response, flash, redirect, render_template, request, url_for

import feedback as feedback_module
import scheduler
import service
import storage

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

# Authentification HTTP Basic optionnelle (recommandée : l'app peut supprimer des fichiers)
APP_USER = os.environ.get("APP_USER", "admin")
APP_PASSWORD = os.environ.get("APP_PASSWORD", "")


@app.before_request
def require_auth():
    if not APP_PASSWORD:
        return None
    auth = request.authorization
    if auth and auth.username == APP_USER and secrets.compare_digest(auth.password or "", APP_PASSWORD):
        return None
    return Response("Authentification requise", 401, {"WWW-Authenticate": 'Basic realm="PZ-PlexDeletion"'})


@app.template_filter("fdate")
def fdate(ts):
    return datetime.fromtimestamp(ts).strftime("%d/%m/%Y") if ts else "Jamais"


@app.template_filter("fdate_time")
def fdate_time(ts):
    return datetime.fromtimestamp(ts).strftime("%d/%m/%Y %H:%M") if ts else "—"


@app.template_filter("days_ago")
def days_ago(ts):
    return int((time.time() - ts) // 86400) if ts else "—"


@app.template_filter("fsize")
def fsize(num):
    num = float(num or 0)
    for unit in ("o", "Ko", "Mo", "Go"):
        if num < 1024:
            return f"{num:.1f} {unit}"
        num /= 1024
    return f"{num:.1f} To"


def _int(value):
    return int(value or 0)


def _filtered_candidates():
    data = storage.load_data("candidates.json", {"scanned_at": None, "items": [], "errors": []})
    query = request.args.get("q", "").strip()
    kind = request.args.get("type", "")
    if kind not in ("movie", "show"):
        kind = ""
    shown = data["items"]
    if query:
        shown = [i for i in shown if query.lower() in (i.get("title") or "").lower()]
    if kind:
        shown = [i for i in shown if i.get("type") == kind]
    return data, shown, query, kind


@app.get("/candidats")
def index():
    cfg = storage.load_config()
    data, shown, query, kind = _filtered_candidates()
    total = sum(i.get("size_bytes", 0) for i in data["items"])
    missing = storage.load_data("missing_torrents.json", {"items": []})
    no_torrent = {i["rating_key"] for i in missing.get("items", [])}
    return render_template("index.html", cfg=cfg, data=data, total=total, shown=shown, query=query, kind=kind, no_torrent=no_torrent)


@app.get("/export.csv")
def export_csv():
    import csv
    import io

    _, shown, _, _ = _filtered_candidates()
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";")
    writer.writerow(["Titre", "Année", "Type", "Ajouté le", "Ajouté il y a (jours)", "Dernière lecture",
                     "Lectures", "Taille (octets)", "Chemin", "Rating key"])
    now = time.time()
    for it in shown:
        added = it.get("added_at")
        last = it.get("last_viewed_at")
        writer.writerow([
            it.get("title") or "",
            it.get("year") or "",
            "Film" if it.get("type") == "movie" else "Série",
            datetime.fromtimestamp(added).strftime("%d/%m/%Y") if added else "",
            int((now - added) // 86400) if added else "",
            datetime.fromtimestamp(last).strftime("%d/%m/%Y") if last else "Jamais",
            it.get("plays") or 0,
            it.get("size_bytes") or 0,
            it.get("path") or "",
            it.get("rating_key") or "",
        ])
    # BOM pour qu'Excel lise correctement les accents
    body = "\ufeff" + out.getvalue()
    filename = f"candidats-{datetime.now().strftime('%Y%m%d-%H%M')}.csv"
    return Response(body, mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@app.post("/scan")
def scan():
    try:
        result = service.scan()
        flash(f"Analyse terminée : {len(result['items'])} élément(s) à supprimer.", "ok")
        for err in result["errors"]:
            flash(f"Avertissement : {err}", "err")
    except Exception as exc:
        flash(f"Erreur d'analyse : {exc}", "err")
    return redirect(url_for("index"))


@app.post("/delete/<rating_key>")
def delete(rating_key):
    try:
        mode, message = service.delete_item(rating_key)
        if mode == "simulation":
            flash(f"Simulation : aucun fichier supprimé (mode simulation actif). {message}", "ok")
        else:
            flash(f"Élément supprimé. {message}", "ok")
    except Exception as exc:
        flash(str(exc), "err")
    return redirect(url_for("index"))


@app.post("/exclude/<rating_key>")
def exclude(rating_key):
    try:
        service.exclude_item(rating_key, request.form.get("reason", "").strip())
        flash("Ajouté à la liste d'exclusion.", "ok")
    except Exception as exc:
        flash(str(exc), "err")
    return redirect(url_for("index"))


@app.get("/item/<rating_key>")
def item_detail(rating_key):
    data = storage.load_data("candidates.json", {"items": [], "warnings": []})
    found = next(
        (i for i in data.get("items", []) + data.get("warnings", []) if i["rating_key"] == rating_key),
        None,
    )
    if not found:
        flash("Élément introuvable, relancez une analyse.", "err")
        return redirect(url_for("index"))
    torrents, torrents_error = service.item_torrents(found)
    return render_template("item.html", it=found, torrents=torrents, torrents_error=torrents_error)


@app.get("/exclusions")
def exclusions():
    return render_template("exclusions.html", exclusions=storage.load_data("exclusions.json", []))


@app.post("/exclusions/<rating_key>/remove")
def remove_exclusion(rating_key):
    service.remove_exclusion(rating_key)
    flash("Retiré de la liste d'exclusion.", "ok")
    return redirect(url_for("exclusions"))


@app.get("/history")
def history():
    return render_template("history.html", history=storage.load_data("history.json", []))


def _next_run(sched, last_run, now):
    if not sched.get("enabled"):
        return None
    if sched.get("mode") == "interval":
        if not last_run:
            return now  # aucun scan encore : le planificateur part dans les 30 s
        return last_run + int(sched.get("interval_hours") or 24) * 3600
    try:
        hh, mm = (sched.get("daily_time") or "08:00").split(":")
        target = datetime.fromtimestamp(now).replace(hour=int(hh), minute=int(mm), second=0, microsecond=0)
    except ValueError:
        return None
    target_ts = target.timestamp()
    if target_ts <= now:
        if last_run and last_run >= target_ts:
            return (target + timedelta(days=1)).timestamp()
        return now
    return target_ts


@app.get("/")
def dashboard():
    cfg = storage.load_config()
    now = time.time()
    data = storage.load_data("candidates.json", {"scanned_at": None, "items": [], "warnings": [], "errors": []})
    items = data.get("items", [])
    warnings = data.get("warnings", [])
    history_entries = storage.load_data("history.json", [])
    sched_state = storage.load_data("schedule_state.json", {"last_run": None, "last_error": None, "last_new": 0})
    sched = cfg.get("schedule", {})

    def size(lst):
        return sum(i.get("size_bytes") or 0 for i in lst)

    movies = [i for i in items if i.get("type") == "movie"]
    shows = [i for i in items if i.get("type") == "show"]
    never_watched = [i for i in items if not i.get("last_viewed_at")]
    added_days = [(now - i["added_at"]) / 86400 for i in items if i.get("added_at")]
    top = sorted(items, key=lambda i: i.get("size_bytes") or 0, reverse=True)[:8]

    real = [h for h in history_entries if h.get("mode") != "simulation"]
    simulated = [h for h in history_entries if h.get("mode") == "simulation"]
    freed_by_type = {"movie": 0, "show": 0}
    for h in real:
        if h.get("type") in freed_by_type:
            freed_by_type[h["type"]] += h.get("size_bytes") or 0

    stats = {
        "candidates": len(items),
        "candidates_size": size(items),
        "movies": len(movies),
        "movies_size": size(movies),
        "shows": len(shows),
        "shows_size": size(shows),
        "never_watched": len(never_watched),
        "never_watched_size": size(never_watched),
        "avg_added_days": int(sum(added_days) / len(added_days)) if added_days else None,
        "warnings": len(warnings),
        "errors": len(data.get("errors", [])),
        "exclusions": len(storage.load_data("exclusions.json", [])),
        "history_total": len(history_entries),
        "history_real": len(real),
        "history_simulated": len(simulated),
        "freed_total": sum(h.get("size_bytes") or 0 for h in real),
        "freed_movies": freed_by_type["movie"],
        "freed_shows": freed_by_type["show"],
    }

    next_run = _next_run(sched, sched_state.get("last_run"), now)
    connections = service.test_connections(cfg) if request.args.get("check") else None

    return render_template(
        "dashboard.html",
        cfg=cfg,
        data=data,
        stats=stats,
        top=top,
        recent=history_entries[:8],
        rules=cfg.get("rules", {}),
        sched=sched,
        sched_state=sched_state,
        next_run=next_run,
        webhook_set=bool(cfg.get("notifications", {}).get("discord_webhook")),
        connections=connections,
        now=now,
    )

@app.get("/sans-torrent")
def missing_torrents_page():
    data = storage.load_data("missing_torrents.json", {"checked_at": None, "total": 0, "unmanaged": 0, "items": [], "errors": []})
    return render_template("sans_torrent.html", data=data)


@app.post("/sans-torrent/check")
def check_missing_torrents():
    try:
        result = service.missing_torrents()
        flash(f"Vérification terminée : {len(result['items'])} élément(s) sans torrent qBittorrent.", "ok")
        for err in result["errors"][:5]:
            flash(f"Avertissement : {err}", "err")
    except Exception as exc:
        flash(f"Erreur de vérification : {exc}", "err")
    return redirect(url_for("missing_torrents_page"))


@app.route("/reset", methods=["POST"])
def reset():
    storage.reset_all()
    flash("Site remis à zéro : configuration et données effacées.", "ok")
    return redirect(url_for("settings"))


@app.route("/feedback", methods=["GET", "POST"])
def feedback():
    cfg = storage.load_config()
    relay_url = cfg.get("feedback", {}).get("relay_url", "")
    if request.method == "POST":
        if not relay_url:
            flash("Retour non envoyé : URL du relais non configurée dans Configuration.", "err")
            return redirect(url_for("feedback"))
        f = request.form
        try:
            feedback_module.send_feedback(
                relay_url,
                kind=f.get("kind", ""),
                title=f.get("title", ""),
                message=f.get("message", ""),
                username=f.get("username", ""),
                contact=f.get("contact", ""),
                section=f.get("section", ""),
                user_agent=request.headers.get("User-Agent", ""),
            )
            flash("Merci, votre retour a bien été envoyé.", "ok")
            return redirect(url_for("dashboard"))
        except ValueError as exc:
            flash(f"Retour non envoyé : {exc}", "err")
        except Exception as exc:
            flash(f"Retour non envoyé : {exc}", "err")
    return render_template("feedback.html", relay_configured=bool(relay_url))


@app.route("/settings", methods=["GET", "POST"])
def settings():
    if request.method == "POST":
        f = request.form
        cfg = storage.load_config()
        try:
            cfg["plex"] = {"url": f.get("plex_url", "").strip(), "token": f.get("plex_token", "").strip()}
            cfg["radarr"] = {"url": f.get("radarr_url", "").strip(), "api_key": f.get("radarr_key", "").strip()}
            cfg["sonarr"] = {"url": f.get("sonarr_url", "").strip(), "api_key": f.get("sonarr_key", "").strip()}
            cfg["tautulli"] = {"url": f.get("tautulli_url", "").strip(), "api_key": f.get("tautulli_key", "").strip()}
            cfg["qbittorrent"] = {
                "url": f.get("qbit_url", "").strip(),
                "username": f.get("qbit_user", "").strip(),
                "password": f.get("qbit_password", "").strip() or cfg.get("qbittorrent", {}).get("password", ""),
            }
            cfg["rules"] = {
                "types": [t for t in f.getlist("types") if t in ("movie", "show")],
                "min_age_days": _int(f.get("min_age_days")),
                "last_watched_days": _int(f.get("last_watched_days")),
                "max_plays": None if f.get("max_plays", "").strip() == "" else _int(f.get("max_plays")),
                "min_size_gb": float(f.get("min_size_gb") or 0),
            }
            cfg["dry_run"] = "dry_run" in f
            mode = f.get("schedule_mode", "daily")
            if mode not in ("daily", "interval"):
                mode = "daily"
            daily_time = f.get("daily_time", "08:00").strip()
            datetime.strptime(daily_time, "%H:%M")  # lève ValueError si format invalide
            interval_hours = _int(f.get("interval_hours")) or 24
            if interval_hours < 1:
                raise ValueError("interval")
            cfg["schedule"] = {
                "enabled": "schedule_enabled" in f,
                "mode": mode,
                "daily_time": daily_time,
                "interval_hours": interval_hours,
            }
            cfg["notifications"] = {"discord_webhook": f.get("discord_webhook", "").strip()}
            cfg["feedback"] = {"relay_url": f.get("feedback_relay_url", "").strip()}
            storage.save_config(cfg)
        except ValueError:
            flash("Valeurs numériques invalides, rien n'a été enregistré.", "err")
            return redirect(url_for("settings"))

        if f.get("action") == "test":
            for name, ok, msg in service.test_connections(cfg):
                flash(f"{name} : {msg}", "ok" if ok else "err")
            if cfg["notifications"]["discord_webhook"]:
                try:
                    scheduler.send_discord(cfg["notifications"]["discord_webhook"], "Test de notification PZ-PlexDeletion : OK")
                    flash("Discord : message de test envoyé", "ok")
                except Exception as exc:
                    flash(f"Discord : échec ({exc})", "err")
        else:
            flash("Configuration enregistrée.", "ok")
        return redirect(url_for("settings"))

    return render_template("settings.html", cfg=storage.load_config())


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8089, debug=False)
else:
    scheduler.start()
