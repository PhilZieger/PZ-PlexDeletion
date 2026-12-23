# PZ-PlexDeletion

Outil qui analyse votre bibliothèque Plex et propose les films/séries à supprimer selon vos règles
(date d'ajout, dernière lecture, nombre de lectures, taille). La suppression passe par Radarr/Sonarr
(fichiers + entrée de la bibliothèque).

## Fonctionnement

- **Plex** : date d'ajout, dernière lecture, nombre de lectures.
- **Radarr / Sonarr** : identification et suppression réelle (fichiers inclus), taille sur disque.
- Les règles sont combinées en **ET** : un élément doit remplir toutes les conditions actives.
- Un élément absent de Radarr/Sonarr est affiché mais ne peut pas être supprimé.
- **Mode simulation activé par défaut** : rien n'est supprimé tant que vous ne le désactivez pas dans Configuration.
- **qBittorrent** : à la suppression, les torrents liés (y compris cross-seeds) sont supprimés aussi.
- **Tautulli** (optionnel) : complète l'historique de lecture quand Plex l'a perdu.

## Pages

- **Tableau de bord** (`/`) : résumé de la bibliothèque et des derniers résultats.
- **Candidats** (`/candidats`) : liste à supprimer, export CSV, étiquettes :
  - « Absent de qBittorrent » : aucun torrent trouvé (état de la dernière vérification).
  - « Hors Radarr/Sonarr » (violet) : titre non géré par Radarr/Sonarr ; sa suppression se fait à la main.
  - « Taille inconnue » : taille à 0 octet, à vérifier.
- **Sans torrent** (`/sans-torrent`) : films et séries sans torrent qBittorrent, avec leur taille.
- **Retour** (`/feedback`) : formulaire (bug ou suggestion) envoyé au relais de retours. L'URL du relais se configure dans Réglages (« Retours utilisateurs »). Le relais doit être joignable depuis le conteneur de l'app ; l'envoi se fait côté serveur.
- **Réglages** : connexions, règles, scan planifié, notifications, URL du relais de retours.
- **Remise à zéro** : efface la configuration et les données (bouton POST `/reset`).

Chaque analyse (manuelle ou planifiée) lance aussi la vérification « Sans torrent ».

## Lancement (Docker, sur le serveur)

1. Copier le dossier sur le serveur, modifier `APP_PASSWORD` dans `docker-compose.yml`.
2. `docker compose up -d --build`
3. Ouvrir `http://IP_SERVEUR:8089`, aller dans **Configuration** et renseigner Plex, Radarr et Sonarr
   (utiliser les IP/noms de conteneurs accessibles depuis le conteneur, ex. `http://192.168.1.10:7878`).
4. Cliquer **Enregistrer et tester les connexions**, puis **Lancer une analyse**.

Les données (config, exclusions, historique) sont dans `./data`.

## Déploiement avec Arcane

Utiliser `docker-compose.arcane.yml` (build depuis le dépôt Git). Les données sont dans `./config:/app/data`.
Arcane clone la branche par défaut : après chaque modification, faire `git push`, puis **Rebuild** dans Arcane.

## Développement local

```
pip install -r requirements.txt
python app.py        # http://localhost:8089
```

## Scan planifié et notifications Discord

Dans **Paramètres** :
- **Scan planifié** : chaque jour à une heure fixe (HH:MM) ou toutes les N heures.
- **Notifications Discord** : collez l'URL d'un webhook Discord. Un message est envoyé seulement quand de nouveaux candidats apparaissent après un scan planifié. Le bouton « Enregistrer et tester les connexions » envoie aussi un message de test.

Le scan planifié ne supprime jamais rien : il ne fait que produire la liste des candidats. Le planificateur tourne dans le processus de l'application, donc gardez `-w 1` dans gunicorn.

## Points d'attention

- Ne pas exposer l'interface sur Internet sans reverse proxy HTTPS ; l'auth Basic est fournie mais basique.
- La correspondance Plex ↔ Radarr/Sonarr se fait sur **titre + année**.
- Une suppression Radarr/Sonarr sans « liste d'exclusion » d'import peut être re-téléchargée si une liste d'import est active.
