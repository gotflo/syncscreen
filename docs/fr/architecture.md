# Architecture

Cette page s'adresse aux développeurs et à ceux qui veulent piloter
SyncScreen depuis un autre programme. La liste des routes est dans la
[version anglaise](../en/architecture.md#api).

## Les parties

Chaque PC lance le même programme, `syncscreen serve`. Il joue trois rôles :

| Rôle | Module | Fait |
|---|---|---|
| Poste | `capture.py` | Capture les écrans du PC, encode un fichier par écran, répond aux mesures d'horloge. |
| Régie | `control.py` | Prépare une séance sur plusieurs postes, bascules, marqueurs, assemblage final. |
| Page web | `web.py`, `templates/`, `static/` | La page, l'API REST et les événements en temps réel. |

Autour d'eux :

| Module | Fait |
|---|---|
| `host.py` | PC hôte : lien vers l'hôte, régie partagée vue par les membres, garde qui empêche un membre de démarrer seul. |
| `clock.py` | Écart et dérive d'horloge entre PC (échanges du type NTP, droite robuste). |
| `compose.py` | Plan et rendu de la vidéo finale à partir des enregistrements complets et des bascules ; mélange du son. |
| `audio.py` | Son de l'écran et micro : captation datée par l'horloge du poste, fichiers FLAC. |
| `ffmpeg.py` | Choix de l'encodeur (NVENC, Quick Sync, AMF, x264) et réglages selon la définition. |
| `validate.py` | Test par flash : trouve les flashs dans les vidéos et mesure l'erreur restante. |
| `report.py`, `export.py` | Rapport de synchro ; exports EDL, OTIO et FCPXML. |
| `director.py` | Réalisateur automatique : activité par écran, proposition ou bascule. |
| `schedule.py` | Enregistrements programmés. |
| `lsl.py` | Sortie Lab Streaming Layer. |
| `auth.py`, `network.py` | Requêtes signées entre PC, recherche sur le réseau. |
| `assistant.py`, `ai/` | Assistant, fournisseurs d'IA, outils, serveur MCP, outils LangChain, voix. |

## Les noms

- Un **poste** est un PC qui fait tourner SyncScreen. Son identifiant est
  `local` pour ce PC et `ip:port` pour les autres.
- Une **source** est un écran d'un poste : `poste#écran`, par exemple
  `local#1` ou `192.168.1.20:5000#2`.
- Un **enregistrement** est un fichier d'une source : `poste/fichier`. Un
  écran qui quitte la séance puis y revient donne deux enregistrements.

## Une séance

1. La régie vérifie chaque poste, mesure les horloges et envoie `start` avec
   les écrans choisis.
2. Chaque poste enregistre chaque écran dans son propre fichier, avec l'heure
   de chaque image. Cocher un écran pendant la séance envoie `add` ; le
   décocher envoie `remove`. Il enregistre aussi le son choisi pour lui
   (`screen`, `mic`), un fichier FLAC par source.
3. Les bascules et les marqueurs sont notés avec l'horloge de la régie.
4. À l'arrêt, la régie rassemble les fichiers, convertit chaque heure dans sa
   propre horloge (écart et dérive par poste), puis assemble la vidéo finale.
   Elle écrit `session.json`, le rapport et les exports.

La vidéo finale suit les bascules. Quand l'écran à l'antenne n'a pas d'image
à un moment (il est sorti, ou pas encore entré), l'écran précédent reste
affiché.

Le son ne suit pas les bascules : chaque fichier son est mélangé sur toute la
vidéo, à sa place dans le temps. Un bloc de son est lu un peu après sa
captation. Le plus petit retard sur une seconde date le premier échantillon.
Un saut brusque de ce retard (plus de 50 ms) est du son perdu ou doublé : du
silence est ajouté, ou du son retiré, pour que la suite reste en place.
L'horloge de la carte son et celles des PC avancent ou retardent un peu. À
l'assemblage, un échantillon est doublé ou retiré à intervalles réguliers :
le son tient alors exactement sa durée sur l'horloge de la régie. Des bips de
test tombent à 0,1 ms près dans la vidéo finale (mesuré). Le son d'un PC est
placé avec le même décalage d'horloge que ses images : ils restent ensemble,
même quand ce décalage est mesuré à quelques millisecondes près. FLAC n'ajoute aucun
retard au début, contrairement à AAC (21 ms).

## PC hôte

`host.json` garde l'adresse de l'hôte, ou `self` sur l'hôte lui-même. Les
membres suivent les événements de l'hôte et lui envoient chaque ordre. L'hôte
renvoie son adresse toutes les 10 secondes aux membres qui l'auraient
oubliée. Un membre refuse les ordres d'enregistrement qui ne viennent pas de
son hôte.

## Temps réel

`GET /api/events` est un flux Server-Sent Events. Chaque événement contient
l'état complet ; `GET /api/control` donne le même état une fois. Les
requêtes qui changent quelque chose sont des `POST` avec un corps JSON. Les
requêtes d'un autre PC sont signées (voir [SECURITY.md](../../SECURITY.md)) ;
celles du PC lui-même sont acceptées.

## Quand un PC tombe

- Un PC qui ne répond plus pendant l'enregistrement est marqué comme perdu.
  S'il était à l'antenne, un autre écran enregistré passe à l'antenne. Quand
  il répond de nouveau sans son enregistrement (il a redémarré), son
  enregistrement est fermé avec ce qui a été vu en dernier, et il rejoint la
  séance tout seul, dans un nouveau fichier.
- La vidéo finale ne lit jamais un enregistrement hors de son propre temps :
  un trou garde la dernière image montrée.
- Si la régie elle-même s'arrête pendant l'enregistrement, son journal
  (`session_journal.json`) reste dans le dossier de la séance. Au redémarrage,
  la séance apparaît comme interrompue et peut être assemblée : les postes
  sont arrêtés et les fichiers rassemblés comme d'habitude.
- Un PC enregistré par une régie muette depuis 10 secondes peut arrêter son
  enregistrement depuis sa propre page.

Les erreurs sont en JSON : `{"error": "texte anglais", "code": "last_screen",
"params": {}}`. La page traduit le code ; la liste est dans
`src/syncscreen/errors.py`.

## Les fichiers d'une séance

```
session_AAAAMMJJ_HHMMSS/
  PC-A_screen1.mp4        enregistrement complet d'un écran
  PC-A_screen1.json       heure de chaque image
  PC-A_screen_sound.flac  son de l'écran (ce que le PC joue)
  PC-A_microphone.flac    micro
  PC-A_microphone.json    heure du premier et du dernier échantillon
  final.mp4               vidéo assemblée
  session.json            plan, horloges, bascules, marqueurs
  sync_report.html/json   rapport de synchro
  session.edl/otio/fcpxml montage pour les logiciels vidéo
```
