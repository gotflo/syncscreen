# SyncScreen : IA agentique locale

Étude de faisabilité et mise en œuvre. Date : 6 décembre 2026.

But : comprendre une demande en français ou en anglais et piloter SyncScreen à la place de l'utilisateur. Démarrer, arrêter, choisir les écrans, changer l'écran affiché, poser des marqueurs, programmer des enregistrements, regarder un écran. Priorité : une IA locale. Le en ligne seulement si le local ne suffit pas.

Légende :
- [M] : mesuré sur ce PC.
- [V] : vérifié sur une page publique, avec l'URL en fin de document.
- [E] : estimé, pas encore mesuré.

## En bref

- L'IA locale est faisable et avantageuse. Le en ligne n'est pas nécessaire.
- Installation en un clic, dans le panneau Assistant : Ollama s'il manque, puis le modèle adapté à la carte graphique. Aucun modèle n'est livré avec SyncScreen.
- Modèle retenu pour une carte de 8 Go : Qwen3.5 4B (`qwen3.5:4b`, 3,3 Go). Sur ce PC, il réussit les 24 commandes pendant un enregistrement de deux écrans, en 2,2 s par réponse, avec 5 Go de mémoire graphique [M].
- Qwen3.5 9B fait un peu moins bien ici (23 sur 24), plus lentement (3,2 s), et prend 7,3 Go sur 8 [M]. Il est conseillé à partir de 10 Go.
- PC sans carte NVIDIA : Qwen3.5 2B sur le processeur [E].
- 13 des 24 commandes testées n'ont besoin d'aucun modèle. Elles passent par une voie rapide écrite en code, en moins de 1 ms [M].
- Arrêter l'enregistrement et retirer un poste demandent toujours un « oui ».

## 1. Le PC étudié

| Élément | Valeur |
|---|---|
| GPU | NVIDIA GeForce RTX 4060 Laptop, 8 188 Mio ; 556 Mio utilisés au repos [M] |
| Processeur | Intel Core i7-13620H, 10 cœurs, 16 fils [M] |
| Mémoire | 16 Go (15,7 Go vus par Windows) [M] |
| Ollama | 0.40.21, installé le 6 décembre 2026 pour la mesure ; modèles `qwen3.5:4b` et `qwen3.5:9b` [M] |

La capture de SyncScreen encode avec NVENC sur ce même GPU (`ffmpeg.py`). Le modèle et l'encodage partagent donc les 8 Go.

## 2. Méthode

- 24 commandes réalistes : 13 en français, 11 en anglais. Exemples : « Démarre l'enregistrement avec les deux écrans du PC 2 », « Retire l'écran 1 », « Montre le PC du simulateur », « Programme un enregistrement demain à 9 h pendant 30 minutes tous les jours de semaine ».
- Une régie de démonstration en mémoire : ce PC (2 écrans), PC-SIM (2 écrans), PC-EEG (1 écran). Rien n'est enregistré, aucun poste n'est contacté.
- On vérifie l'effet, pas les mots de la réponse : écrans choisis, enregistrement lancé ou non, écran affiché, marqueur, enregistrement programmé, aucune action en trop.
- Des réponses de référence passent les 24 cas. Chaque cas est donc faisable avec les outils.
- Fichier : `src/syncscreen/ai/evaluate.py`.

Lancer la mesure :

```
python -m syncscreen.ai.evaluate --fast-path-only
python -m syncscreen.ai.evaluate --model qwen3.5:9b
python -m syncscreen.ai.evaluate --model qwen3.5:9b --no-fast-path
python -m syncscreen.ai.evaluate --model qwen3.5:4b --json
```

La deuxième commande donne la réussite, le temps par message et les jetons par seconde lus dans les compteurs d'Ollama. Le premier chargement du modèle est mesuré à part.

## 3. Résultats mesurés sur ce PC

Sans modèle (voie rapide seule) [M] :

| Mesure | Résultat |
|---|---|
| Cas réussis sans modèle | 13 sur 24 |
| Erreurs | 0 |
| Cas renvoyés au modèle | 11 sur 24 |
| Temps par message (médiane) | 0,3 ms |

Réussis sans modèle : démarrer ; montrer un PC ou un écran (« Montre le PC du simulateur », « Show screen 2 of PC-SIM ») ; retirer ou ajouter un écran d'un PC nommé (« Remove screen 2 of the simulator PC ») ; marqueurs (français et anglais) ; arrêt avec « oui » et avec « no » ; ajout d'un poste par adresse IP ; test de synchronisation ; état ; liste des postes ; poste en panne puis « start without it ».

Laissés au modèle : choix d'écrans au démarrage, sélection d'écrans, retrait d'un écran sans nommer le PC, deux actions dans une phrase, retrait d'un poste, regarder un écran, programmation et annulation d'un enregistrement.

Avec un modèle [M] :

| Mesure | `qwen3.5:4b` | `qwen3.5:9b` |
|---|---|---|
| Téléchargement | 3,3 Go | 6,6 Go |
| Réussis, avec la voie rapide | 24 sur 24, pendant un enregistrement | 23 sur 24 |
| Réussis par le modèle seul | 22 sur 24 | 19 sur 24 |
| Temps par réponse du modèle (médiane ; maximum) | 2,2 s ; 3,5 s | 3,2 s ; 6,5 s |
| Génération | 60 jetons/s | 33 jetons/s |
| Mémoire graphique de la carte, au plus | 5,0 Go | 7,3 Go |

Conditions : Ollama 0.40.21, réflexion désactivée, contexte de 8 192 jetons. Pour le 4B, la mesure a tourné pendant un vrai enregistrement de deux écrans 1080p, encodés par NVENC. L'enregistrement est resté propre : 3 003 images en 100 s, 0,1 % d'images répétées.

Erreurs du modèle seul :
- Le 4B garde l'écran 2 au lieu de le retirer dans « Remove screen 2 of the simulator PC ». Cette phrase passe maintenant par la voie rapide.
- Le 9B oublie parfois de changer l'écran affiché, et il a manqué un marqueur.

Premier chargement : 117 s pour le tout premier modèle après l'installation d'Ollama, puis 13 à 15 s [M]. Le bouton d'installation charge donc le modèle une fois avant d'annoncer « IA locale prête ».

## 4. Modèles candidats pour 8 Go

| Modèle | Étiquette Ollama | Taille | VRAM | Appels d'outils | Vision | Vitesse sur RTX 4060 8 Go |
|---|---|---|---|---|---|---|
| Qwen3.5 9B | `qwen3.5:9b` | 6,6 à 7,6 Go [V1] | 7,1 Go en Q4_K_M, contexte 8 192 (llama.cpp) [V3] | BFCL-V4 66,1 ; TAU2-Bench 79,1 [V2] | oui [V1] | 33 à 37 jetons/s (llama.cpp, Q4_K_M) [V3] |
| Qwen3.5 4B | `qwen3.5:4b` | 3,3 à 4,0 Go [V1] | 4 à 5 Go [E] | BFCL-V4 50,3 ; TAU2-Bench 79,9 [V2] | oui [V1] | 60 à 90 jetons/s [E] |
| Qwen3.5 2B | `qwen3.5:2b` | 2,7 à 3,1 Go [V1] | 3 à 4 Go [E] | non vérifié | oui [V1] | pour le CPU seul |
| Qwen3.5 27B | `qwen3.5:27b` | 17 à 20 Go [V1] | trop grand pour 8 Go | non vérifié | oui [V1] | 3 à 4 jetons/s sur 8 Go, inutilisable [V3] |

Notes :
- Toute la famille Qwen3.5 a les capacités « tools », « vision » et « thinking » dans Ollama, avec 256 000 jetons de contexte [V1]. Licence Apache 2.0.
- BFCL-V4 mesure l'appel de fonctions. Le 9B fait nettement mieux que le 4B (66,1 contre 50,3). TAU2-Bench (agent en plusieurs tours) les place à égalité [V2].
- Des calculateurs en ligne estiment 19 à 27 jetons/s pour le 9B sur une RTX 4060 [V4]. La mesure de [V3] est plus haute. Le GPU portable peut être un peu plus lent que le GPU de bureau [E].
- Un modèle plus grand (27B, 35B) demande une carte de 24 Go. Il peut tourner sur un autre PC du réseau local : `SYNCSCREEN_AI_URL=http://IP:11434`. Les données restent dans le réseau.

## 5. Latence attendue par commande

Taille du texte fixe envoyé au modèle : environ 2 400 jetons (consignes et 13 outils), compté à partir de la longueur du texte [E].

Ce texte ne change jamais. L'heure part avec le message de l'utilisateur, et non dans les consignes. Ollama garde donc ce début en cache : il ne relit que le nouveau message.

Estimation pour Qwen3.5 9B à environ 30 jetons/s, réflexion désactivée [E] :

| Commande | Exemple | Temps estimé |
|---|---|---|
| Voie rapide | « Montre le PC 2 » | moins de 1 ms [M] |
| 1 appel d'outil | « Sur ce PC, sélectionne uniquement le deuxième écran » | 2 à 4 s |
| 2 appels | « Switch to the EEG PC and add a marker baseline » | 3 à 6 s |
| 3 à 4 appels | lire la liste, puis annuler un enregistrement programmé | 5 à 10 s |
| Premier message après le chargement | tout message | plus 5 à 15 s de chargement |

Mesuré ensuite (section 3) : 2,2 s par réponse pour le 4B et 3,2 s pour le 9B. `SYNCSCREEN_AI_KEEP_ALIVE` règle combien de temps le modèle reste chargé.

## 6. Conclusion : local ou en ligne ?

| Critère | Local (Qwen3.5 4B par Ollama) | En ligne (Claude ou autre) |
|---|---|---|
| Qualité | 24 commandes sur 24 avec la voie rapide [M] | Meilleure sur les longues suites d'actions et la lecture fine des écrans [E] |
| Latence | 2 à 4 s ; moins de 1 ms pour la voie rapide [M] | Comparable, selon le réseau [E] |
| Confidentialité | Rien ne sort du réseau local | Le texte et les images d'écran partent chez le fournisseur |
| Coût | Aucun par requête | Payant par jeton |
| Sans Internet | Oui | Non |

Conclusion :
- Ce PC (RTX 4060 8 Go) : local, avec `qwen3.5:4b`. Il réussit au moins autant que le 9B sur ce banc, répond plus vite et laisse 3 Go à la capture [M]. Le 9B prend 7,3 Go sur 8 : trop juste avec la capture et un simulateur.
- Carte de 10 Go ou plus : `qwen3.5:9b`, qui appelle mieux les outils sur les bancs publics [V2].
- PC sans carte NVIDIA : `qwen3.5:2b` sur le processeur [E]. La voie rapide garde les commandes fréquentes instantanées. La voix reste possible sur le processeur.
- Le bouton d'installation suit ces règles (`ai/setup.py`). Si plusieurs modèles sont installés, un modèle connu trop gros pour la carte passe après ceux qui tiennent.
- Le en ligne n'est utile que pour des demandes longues et complexes, ou pour décrire finement un écran. Il faut alors le choisir exprès : `SYNCSCREEN_AI_PROVIDER=anthropic` (modèle `claude-opus-5-5`), ou un service compatible OpenAI. Il n'est jamais choisi automatiquement.

## 7. Architecture

Chaque message passe par trois couches, dans cet ordre :

1. Confirmation en attente. Après « Confirmer l'arrêt de l'enregistrement ? », un « oui » exécute l'action et un « non » l'annule. Toute autre demande l'abandonne.
2. Voie rapide (`ai/fastpath.py`). Des phrases simples et complètes, reconnues en code. Une phrase ambiguë ou composée va au modèle.
3. Modèle avec outils (`ai/tools.py`). 13 outils, 8 étapes au plus par message.

Ce que le code fait pour aider un petit modèle :
- Les noms sont résolus dans le code : « PC 2 », « PC deux », « le deuxième poste », « ce PC », « le PC du simulateur » (PC-SIM), « l'ordinateur EEG ». Pour les écrans : « écran principal », « second screen », « le dernier », « les deux ».
- Les arguments sont contrôlés. Une erreur dit quoi corriger : arguments permis, valeurs permises, écrans existants, postes connus.
- Les erreurs reviennent au modèle, qui corrige son appel une fois ou explique le problème.
- Arrêter et retirer un poste : SyncScreen pose la question lui-même, même quand le modèle appelle l'outil. Arrêter sans enregistrement en cours ne demande rien.
- Un poste qui ne peut pas démarrer : la réponse le nomme. « Démarre sans lui » relance sans ce poste, même sans modèle.
- Le modèle ne voit pas les images s'il n'a pas la vision. Une image d'écran n'est gardée que pour la demande qui l'a prise.

Confidentialité :
- `auto` (par défaut) ne prend qu'un modèle local, servi par Ollama sur ce PC ou sur le réseau local.
- Les modèles « cloud » d'Ollama ne sont jamais pris d'office.
- `status()["privacy"]` vaut `local` ou `online`. L'interface peut l'afficher.
- Sans modèle, le panneau Assistant propose le bouton « Installer l'IA locale ». Le message d'erreur donne aussi les commandes Ollama.

Autres agents :
- Serveur MCP (`ai/mcp_server.py`, `run_mcp(port)`, paquet `syncscreen[mcp]`). Il relie Claude Code ou un autre client MCP à SyncScreen, par les routes HTTP locales.
- Outils LangChain (`ai/langchain_tools.py`, paquet `syncscreen[langchain]`).
- Les deux utilisent la même liste d'outils que l'assistant. Ces agents confirment eux-mêmes les actions sensibles.

## 8. Réglages

| Variable | Rôle | Défaut |
|---|---|---|
| `SYNCSCREEN_AI_PROVIDER` | `auto` (local seul), `ollama`, `openai`, `anthropic`, `off` | `auto` |
| `SYNCSCREEN_AI_MODEL` | nom du modèle | le meilleur modèle installé |
| `SYNCSCREEN_AI_URL` | adresse d'Ollama ou d'un serveur compatible OpenAI | `http://127.0.0.1:11434` |
| `SYNCSCREEN_AI_KEY` | clé d'un service compatible OpenAI | aucune |
| `SYNCSCREEN_AI_VISION` | forcer la vision (`1` ou `0`) | selon le modèle |
| `SYNCSCREEN_AI_THINK` | laisser le modèle réfléchir (`1`) | désactivé |
| `SYNCSCREEN_AI_CONTEXT` | contexte d'Ollama en jetons | 8 192 |
| `SYNCSCREEN_AI_KEEP_ALIVE` | durée de chargement du modèle | réglage d'Ollama |
| `SYNCSCREEN_AI_TIMEOUT` | délai d'une réponse, en secondes | 300 |
| `SYNCSCREEN_AI_FAST_PATH` | `0` envoie tout au modèle | `1` |
| `SYNCSCREEN_AI_EFFORT` | effort de Claude, si choisi | `low` |
| `SYNCSCREEN_WHISPER_MODEL` | modèle de transcription | `small` |
| `SYNCSCREEN_WHISPER_DEVICE` | `cpu` ou `cuda` | `cpu` |

Sans `SYNCSCREEN_AI_MODEL`, SyncScreen prend le premier modèle installé qui sait appeler des outils, dans un ordre fixé dans `providers.py` : les grands modèles d'abord, puis les moyens comme `qwen3.5:9b`, puis les petits comme `qwen3.5:4b`.

## 9. Fonctions autour de l'assistant

| Fonction | État |
|---|---|
| Commande vocale : faster-whisper `small` en int8 sur le processeur | en place (`ai/voice.py`) |
| Regarder un écran avec le même modèle (vision de Qwen3.5) | en place (outil `look_at_screen`) |
| Proposer l'écran à montrer | en place, sans modèle : le réalisateur automatique (`director.py`) |
| Chapitres et résumé après la séance, depuis les marqueurs et la voix | piste |
| Floutage des données sensibles à l'écran | piste |
| Ajustement fin (LoRA) d'un petit modèle sur les commandes SyncScreen | seulement si la mesure de la section 2 devient trop basse |

La voix tourne sur le processeur (`small`, int8) : la mémoire graphique reste
au modèle et à la capture.

## 10. Fichiers

- `src/syncscreen/assistant.py` : les trois couches, la confirmation, la voix.
- `src/syncscreen/ai/providers.py` : Ollama, compatible OpenAI, Claude ; `auto` local seul.
- `src/syncscreen/ai/tools.py` : 13 outils, résolution des noms, contrôle des arguments.
- `src/syncscreen/ai/fastpath.py` : voie rapide et réponses en français et en anglais.
- `src/syncscreen/ai/evaluate.py` : les 24 commandes et la mesure.
- `src/syncscreen/ai/voice.py`, `ai/mcp_server.py`, `ai/langchain_tools.py`.
- `src/syncscreen/ai/setup.py` : installation à la demande (Ollama, modèle, premier chargement) et choix du modèle selon la carte graphique.
- Routes, interface (boutons Oui et Non, bouton d'installation) et commande `syncscreen mcp`.
- Tests : `tests/test_ai_*.py`, `tests/test_assistant.py`.

Reste à mesurer : `qwen3.5:2b` sur un PC sans carte NVIDIA.

## Sources

- [V1] https://ollama.com/library/qwen3.5 (étiquettes, tailles, capacités)
- [V2] https://deepinfra.com/Qwen/Qwen3.5-9B (tableau de la fiche du modèle : BFCL-V4, TAU2-Bench, IFEval) ; même valeur pour le 9B sur https://www.together.ai/models/qwen3-5-9b
- [V3] https://dev.to/plasmon_imp/i-pitted-3-qwen35-models-against-each-other-on-an-rtx-4060-8gb-what-spec-sheets-dont-tell-you-ko0 (RTX 4060 8 Go, llama.cpp, Q4_K_M, contexte 8 192)
- [V4] https://willitrunai.com/can-run/hf-lmstudio-community--qwen3-5-9b-gguf-on-rtx-4060-8gb (estimation d'un calculateur, pas une mesure)
