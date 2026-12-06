# SyncScreen

[![CI](https://github.com/gotflo/syncscreen/actions/workflows/ci.yml/badge.svg)](https://github.com/gotflo/syncscreen/actions/workflows/ci.yml)
[![Licence : MIT](https://img.shields.io/badge/licence-MIT-blue.svg)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)

Enregistrement d'écrans synchronisé sur un ou plusieurs PC, avec bascule en
direct, montage non destructif et vidéo finale alignée à l'image près.

[English version](README.md)

SyncScreen enregistre les écrans que vous choisissez, sur ce PC et sur
d'autres PC du même réseau, à leur définition native (jusqu'à la 4K), avec
leur son. Pendant l'enregistrement, vous choisissez l'écran qui passe dans la
vidéo, comme dans une régie. À la fin, SyncScreen assemble une seule vidéo,
corrigée des écarts d'horloge entre les PC. Chaque enregistrement complet est
gardé : le montage peut donc être refait plus tard.

L'outil est pensé pour les laboratoires, les simulateurs et les salles de
cours : études d'utilisateurs, formations, tutoriels tournés sur plusieurs
machines à la fois.

## Sommaire

- [Fonctions](#fonctions)
- [Configuration requise](#configuration-requise)
- [Installation](#installation)
- [Prise en main](#prise-en-main)
- [Réglages d'enregistrement](#réglages-denregistrement)
- [Ligne de commande](#ligne-de-commande)
- [Comment marche la synchronisation](#comment-marche-la-synchronisation)
- [Assistant](#assistant)
- [Sécurité](#sécurité)
- [Développement](#développement)
- [Documentation](#documentation)
- [Citation et licence](#citation-et-licence)

## Fonctions

**L'enregistrement**

- **Les écrans de votre choix.** Votre écran principal, plusieurs écrans d'un
  PC ou des écrans de plusieurs PC. Cochez ou décochez un écran à tout moment,
  même pendant l'enregistrement : il entre dans la vidéo ou en sort aussitôt.
- **Des images nettes.** Définition native jusqu'à 3840x2160, encodage
  matériel quand il existe (NVIDIA NVENC, Intel Quick Sync, AMD AMF), vidéo
  finale de la Full HD à la 4K. La qualité **Max** garde la couleur de chaque
  pixel (4:4:4).
- **Le son.** Chaque PC peut enregistrer le son de son écran (ce qu'il joue)
  et son micro (les voix et la pièce autour).
- **Le pointeur de la souris.** Dessiné avec sa vraie forme, à sa place, sur
  l'écran où il se trouve.
- **Enregistrements programmés.** Une fois, chaque jour ou certains jours de
  la semaine.

**Plusieurs PC**

- **La même application sur chaque PC.** N'importe quel PC peut piloter
  l'enregistrement, ou un PC désigné hôte gère les autres.
- **Une synchronisation vérifiable.** L'écart et la dérive d'horloge de
  chaque PC sont mesurés pendant la séance et corrigés pour chaque
  enregistrement. Un test par flash mesure l'erreur qui reste dans les vidéos,
  et chaque séance reçoit un rapport de synchro (HTML et JSON).
- **Résistant aux pannes.** Un PC perdu pendant l'enregistrement est repéré,
  un autre écran passe à l'antenne, et le PC revient tout seul dès qu'il
  répond. Une séance coupée par un plantage peut quand même être assemblée.

**Le pilotage en direct**

- **Temps réel.** Toutes les pages ouvertes montrent le même état au même
  moment : enregistrement, écrans, bascules, marqueurs. Une sortie programme
  en direct montre l'écran à l'antenne.
- **Réalisateur automatique** (facultatif). Il propose, ou fait, une bascule
  quand l'activité passe sur un autre écran.
- **Assistant** (facultatif). Pilotez l'enregistrement en français ou en
  anglais courant, à l'écrit ou à la voix, avec un modèle qui tourne sur
  votre propre PC.

**Après la séance**

- **Montage non destructif.** `syncscreen compose` refait la vidéo avec
  d'autres bascules. Exports pour les logiciels de montage : EDL,
  OpenTimelineIO, FCPXML.
- **Lab Streaming Layer.** Horodatage de chaque image et marqueurs
  d'événements, pour aligner les vidéos avec l'EEG, l'oculométrie ou d'autres
  signaux.

## Configuration requise

- Windows 10 ou 11. SyncScreen est développé et testé sous Windows. Linux et
  macOS sont pris en charge par le code mais moins testés : le pointeur de la
  souris n'est dessiné que sous Windows, et macOS n'enregistre que le micro.
- Python 3.10 ou plus récent.
- ffmpeg. S'il n'est pas installé, l'option `ffmpeg` en fournit un.
- Facultatif : une puce graphique NVIDIA, Intel ou AMD pour l'encodage
  matériel. La 4K à 30 images par seconde en a besoin.

## Installation

```
git clone https://github.com/gotflo/syncscreen.git
cd syncscreen
```

Sous Windows, le plus simple est le lanceur : double-cliquez sur
`scripts/windows/start.cmd`. La première fois, il crée un environnement
Python et y installe SyncScreen. Ensuite, il ouvre la page.

Avec pip, sur tout système :

```
python -m venv .venv
.venv\Scripts\activate             (Windows)
source .venv/bin/activate          (Linux, macOS)
pip install -e ".[ffmpeg,lsl]"
syncscreen
```

La page s'ouvre à l'adresse `http://localhost:5000`. Les enregistrements vont
dans `~/SyncScreen` (à changer avec `--data-dir` ou la variable
`SYNCSCREEN_HOME`).

Options d'installation :

| Option | Ajoute |
|---|---|
| `ffmpeg` | un exécutable ffmpeg, s'il n'y en a pas |
| `lsl` | la sortie Lab Streaming Layer |
| `voice` | les commandes vocales, transcrites sur ce PC (faster-whisper) |
| `mcp` | un serveur MCP, pour piloter SyncScreen depuis un client MCP |
| `langchain` | les outils SyncScreen pour LangChain |
| `ai` | le fournisseur d'assistant en ligne (Anthropic) |

Le paquet ne contient aucun poids de modèle. Le modèle de l'assistant n'est
téléchargé que si vous le demandez (voir [Assistant](#assistant)).

## Prise en main

1. Lancez SyncScreen. Votre écran principal est coché sous **PC et écrans**.
2. Cochez d'autres écrans si vous le voulez. Leurs vignettes montrent ce
   qu'ils affichent.
3. Appuyez sur **Démarrer**. Cliquez sur un écran, ou tapez son numéro, pour
   le montrer dans la vidéo. L'écran encadré en rouge est celui à l'antenne.
4. Appuyez sur **Arrêter**. La vidéo finale apparaît sous **Enregistrements
   de ce PC**, avec le rapport de synchro et les exports.

### Plusieurs PC

1. Installez et lancez SyncScreen sur chaque PC.
2. Copiez `key.txt` du dossier de données du premier PC vers le dossier de
   données des autres. Les PC se prouvent qu'ils ont cette clé ; la clé
   elle-même ne passe jamais sur le réseau.
3. Sur le premier PC, ouvrez **Ajouter un autre PC** et entrez l'adresse de
   l'autre, ou cherchez sur le réseau.
4. Cochez les écrans à enregistrer sur chaque PC.

### PC hôte (facultatif)

Sans hôte, n'importe quel PC peut piloter l'enregistrement. Avec un hôte, un
seul PC a la main : les autres affichent son état, lui envoient leurs ordres
et n'acceptent que ses ordres d'enregistrement. Désignez l'hôte depuis la
carte d'un PC (**Désigner hôte**). Libérez-le depuis le bandeau en haut de la
page.

## Réglages d'enregistrement

**La qualité**, choisie avant l'enregistrement :

| Qualité | Usage |
|---|---|
| Native (par défaut) | Chaque pixel de l'écran, jusqu'à la 4K. |
| Max 4:4:4 | Comme Native, et la couleur de chaque pixel est gardée : le texte coloré, les traits fins et les instruments restent nets. Les fichiers sont 6 à 22 % plus lourds. Ils se lisent avec VLC ou mpv, pas avec le lecteur de Windows. |
| 1080p | Pour un PC qui manque de puissance ou de place sur le disque. |

**Le son**, choisi dans la carte de chaque PC : le son de l'écran, le micro,
les deux ou aucun. Chaque son est gardé dans son propre fichier FLAC sans
perte, daté par l'horloge de son PC. La vidéo finale les mélange sur la même
ligne de temps que les images : des bips de test y tombent à 0,1 ms près. Un
PC sans micro ou sans sortie son enregistre quand même ses écrans, et la page
dit quel son manque.

**Le pointeur de la souris** : affiché par défaut, il peut être caché. Il est
dessiné avec sa vraie forme (flèche, main, curseur de texte), seulement sur
l'écran où il se trouve.

## Ligne de commande

```
syncscreen serve [--port 5000] [--name PC-1] [--data-dir DOSSIER] [--synthetic]
syncscreen compose SEANCE [--switches "0:local#1, 95.5:PC-SIM#2"]
syncscreen export SEANCE
syncscreen report SEANCE
syncscreen mcp [--port 5000]
```

`syncscreen` seul lance `serve`. `--synthetic` remplace la capture par une
mire et un son de test : pratique pour essayer plusieurs postes sur un seul
PC.

## Comment marche la synchronisation

Chaque PC enregistre chacun de ses écrans dans son propre fichier, avec
l'heure de chaque image sur sa propre horloge. Pendant la séance, la régie
mesure l'écart et la dérive de l'horloge de chaque PC, plusieurs fois, par de
courts échanges comme NTP. À l'arrêt, elle rassemble les fichiers, convertit
chaque heure dans sa propre horloge et construit la vidéo finale image par
image, en suivant les bascules. Le son est placé de la même façon, avec le
même écart d'horloge que les images de son PC.

Le test par flash vérifie le résultat de bout en bout : tous les écrans
deviennent blancs au même instant, et SyncScreen mesure dans les vidéos
l'écart entre les flashs. Les détails sont dans
[docs/fr/architecture.md](docs/fr/architecture.md).

## Assistant

L'assistant transforme une phrase en actions : démarrer, arrêter, basculer,
poser un marqueur, cocher un écran, programmer un enregistrement, regarder un
écran. Il n'appelle que les fonctions des boutons de la page, et il demande
avant d'arrêter un enregistrement ou de retirer un PC.

Il tourne **sur votre propre PC par défaut**, avec
[Ollama](https://ollama.com), ou sur un serveur compatible OpenAI de votre
réseau. Rien ne sort de votre réseau. Un fournisseur en ligne peut être
choisi exprès à la place ; vos messages, l'état de la séance et, quand
l'assistant regarde un écran, une image de cet écran lui sont alors envoyés.
La page indique le fournisseur utilisé.

Mise en place : ouvrez le panneau **Assistant** et cliquez sur **Installer
l'IA locale**. SyncScreen installe Ollama s'il manque (Windows, par winget),
télécharge le modèle adapté à la carte graphique, puis le charge une fois.
Ollama garde le modèle dans son propre dossier, jamais dans celui de
SyncScreen. Les commandes simples (démarrer, arrêter, montrer le PC 2, poser
un marqueur, retirer l'écran 2 du PC 2) marchent sans aucun modèle.

| Carte graphique | Modèle | Téléchargement |
|---|---|---|
| NVIDIA, 10 Go ou plus | `qwen3.5:9b` | 6,6 Go |
| NVIDIA, 5 à 10 Go | `qwen3.5:4b` | 3,4 Go |
| plus petite, ou aucune | `qwen3.5:2b`, sur le processeur | 2,7 Go |

Sur une RTX 4060 de 8 Go, `qwen3.5:4b` a réussi 24 commandes de test sur 24
pendant un enregistrement de deux écrans, en 2 s environ par réponse. Sans
le bouton : installez Ollama, puis lancez `ollama pull qwen3.5:4b`.

Les mêmes outils sont offerts à d'autres programmes par un serveur MCP
(`syncscreen mcp`) et par LangChain. Voir
[docs/fr/ia-agentique.md](docs/fr/ia-agentique.md).

## Sécurité

SyncScreen est fait pour un réseau local de confiance. Les requêtes entre PC
sont signées avec une clé partagée, les pages ne répondent qu'aux adresses
privées et suivent une politique de contenu stricte. Voir
[SECURITY.md](SECURITY.md) (en anglais).

## Développement

```
pip install -e ".[dev,ffmpeg]"
ruff check src tests
python -m pytest -q
bandit -q -r src -c pyproject.toml
```

Les tests n'ont besoin d'aucun vrai écran, d'aucun réseau en dehors du PC
lui-même et d'aucun service payant. Deux postes aux écrans de synthèse
peuvent tourner sur un seul PC : voir [CONTRIBUTING.md](CONTRIBUTING.md) (en
anglais).

## Documentation

- [Architecture](docs/fr/architecture.md)
- [Programmer des enregistrements](docs/fr/programmation.md)
- [Assistant : modèles, mesures et réglages](docs/fr/ia-agentique.md)
- En anglais : [contribuer](CONTRIBUTING.md), [journal des
  versions](CHANGELOG.md), [sécurité](SECURITY.md)

## Citation et licence

MIT. Voir [LICENSE](LICENSE). Si vous utilisez SyncScreen pour une recherche,
merci de le citer : [CITATION.cff](CITATION.cff) donne la référence, et
GitHub l'affiche sous **Cite this repository**.
