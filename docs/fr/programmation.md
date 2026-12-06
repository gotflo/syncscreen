# Programmer des enregistrements

SyncScreen peut lancer et arrêter un enregistrement tout seul, à l'heure prévue. Une programmation sert une fois, tous les jours ou certains jours de la semaine.

Le PC où la programmation est créée pilote l'enregistrement. Il démarre tous les postes, les arrête à l'heure de fin, puis assemble la vidéo. C'est la même chose qu'avec le bouton d'enregistrement.

L'application doit rester ouverte sur ce PC. Elle regarde le planning chaque seconde.

## Format d'une programmation

Une programmation est un objet JSON.

| Clé | Obligatoire | Rôle |
|---|---|---|
| `name` | non | Nom affiché. Par défaut : la date et l'heure du début. 80 caractères au plus. |
| `start` | oui | Date et heure locales du début, par exemple `2026-12-07T09:00`. Les secondes sont facultatives. Pas de fuseau horaire. |
| `end` | `end` ou `duration` | Date et heure de la fin. |
| `duration` | `end` ou `duration` | Durée en secondes, de 10 s à 24 h (86400 s). |
| `repeat` | non | `{"every": "day"}` : tous les jours. `{"every": "week", "days": [0, 2]}` : certains jours de la semaine. 0 est le lundi, 6 le dimanche. Sans `days`, le jour de `start` est pris. |
| `screens` | non | Écrans à enregistrer sur chaque poste. Ils sont appliqués juste avant le début. Exemple : `{"local": [1], "a1b2c3": [2]}`. |
| `shown` | non | Identifiant du poste montré au début de la vidéo finale. |
| `enabled` | non | `true` par défaut. Avec `false`, la programmation est gardée mais ne se lance pas. |

On donne `end` ou `duration`, jamais les deux.

Un poste est désigné par son identifiant. `local` est le PC qui pilote. Les autres identifiants sont ceux de la liste des postes du poste de contrôle.

Pour une répétition, `start` donne la première date possible et l'heure de chaque enregistrement. La durée est la même à chaque fois.

Le planning renvoie chaque programmation avec ces champs en plus : `id`, `end` et `duration` (les deux sont toujours présents), `next_start` et `next_end` (prochain passage), `last_run` (dernier passage traité) et `running` (vrai pendant l'enregistrement).

## Exemples

Une fois, 30 minutes :

```json
{"name": "Essai pilote 3", "start": "2026-12-07T09:00", "duration": 1800}
```

Une fois, avec une heure de fin et le PC local montré au début :

```json
{"start": "2026-12-07T14:00", "end": "2026-12-07T15:30", "shown": "local"}
```

Du lundi au vendredi, de 8 h 30 à 9 h :

```json
{"name": "Briefing", "start": "2026-12-07T08:30", "duration": 1800,
 "repeat": {"every": "week", "days": [0, 1, 2, 3, 4]}}
```

Tous les jours à 13 h pendant une heure, avec des écrans choisis :

```json
{"start": "2026-12-08T13:00", "duration": 3600, "repeat": {"every": "day"},
 "screens": {"local": [1], "a1b2c3": [2]}}
```

## Ce qui est refusé

Une programmation est refusée, avec un message qui dit pourquoi, dans ces cas :

- une clé inconnue ;
- une date mal écrite ;
- une fin avant le début ;
- une durée de moins de 10 s ou de plus de 24 h ;
- un enregistrement unique dont le début est passé depuis plus de 60 s ;
- un chevauchement avec une autre programmation active, ou avec l'enregistrement programmé en cours ;
- plus de 200 programmations.

Un seul enregistrement peut tourner à la fois. Un enregistrement peut finir à l'heure où le suivant commence.

## Au moment du début

Le planning applique les écrans choisis, puis lance l'enregistrement.

Un retard de 60 s au plus est toléré.

Si un enregistrement est déjà en cours, le passage est sauté. Il est noté `skipped` dans l'historique.

Si l'enregistrement précédent est en train de finir (récupération des fichiers, assemblage de la vidéo), le planning attend. Il commence dès que c'est fini. L'heure de fin prévue ne change pas : l'enregistrement est donc plus court. S'il ne reste que 5 s ou moins, le passage est sauté.

Conseil : laisser quelques minutes entre deux enregistrements programmés.

## Postes injoignables

Si des postes ne répondent pas au début, le planning essaie une seconde fois sans eux. L'enregistrement a lieu sur les postes joignables. L'historique nomme les postes absents.

Si le PC qui pilote ne peut pas enregistrer, ou si la seconde tentative échoue, le passage est noté `failed`. L'erreur est affichée.

## À la fin

Le planning arrête seulement l'enregistrement qu'il a lancé.

Si quelqu'un l'a arrêté à la main avant la fin, le planning ne fait rien de plus. Le passage est noté `stopped_early`. Un enregistrement lancé à la main n'est jamais arrêté par le planning.

Un enregistrement unique disparaît de la liste après son passage. Il reste dans l'historique, qui garde les 50 derniers passages.

## Modifier ou supprimer

On peut modifier tous les champs d'une programmation. Une valeur `null` retire `repeat`, `screens` ou `shown`.

Pendant un enregistrement programmé :

- changer `end` ou `duration` déplace la fin de l'enregistrement en cours ;
- le début d'un enregistrement unique en cours ne peut plus changer ;
- supprimer ou désactiver la programmation ne coupe pas l'enregistrement. Il continue jusqu'à sa fin prévue. Pour l'arrêter tout de suite, utiliser le bouton d'arrêt.

## Début manqué, PC éteint ou en veille

Si le début est passé depuis plus de 60 s et que l'enregistrement n'a pas commencé, il n'est pas rattrapé. C'est le cas si le PC était éteint ou en veille, ou si l'application était fermée.

Le passage est noté `missed` dans l'historique, avec le nombre de débuts manqués. Une répétition reprend à sa prochaine date.

Si l'application se ferme pendant un enregistrement programmé, le passage est noté `interrupted` au redémarrage.

Conseil : empêcher la mise en veille du PC qui pilote.

## Changement d'heure

Les heures sont celles de l'horloge du PC. Un enregistrement de 9 h reste à 9 h après le changement d'heure.

Au printemps, l'horloge saute une heure, par exemple de 2 h à 3 h. Un début placé dans l'heure sautée n'existe pas ce jour-là : il est noté `missed`. Un enregistrement en cours au moment du saut dure une heure de moins.

À l'automne, une heure passe deux fois. Chaque début n'a lieu qu'une fois. Un enregistrement en cours au moment du retour en arrière dure une heure de plus.

Conseil : ne rien programmer dans cette heure la nuit du changement.

## Historique

Chaque passage est noté avec un état :

| État | Sens |
|---|---|
| `done` | Enregistré jusqu'à la fin prévue. |
| `stopped_early` | Arrêté avant la fin, à la main ou après une erreur. |
| `skipped` | Pas lancé : un enregistrement tournait déjà, le poste de contrôle est resté occupé, ou la programmation était désactivée. |
| `missed` | Début manqué de plus de 60 s. |
| `failed` | Le lancement ou l'arrêt a échoué. |
| `interrupted` | L'application s'est fermée pendant l'enregistrement. |

## Fichier

Les programmations, l'historique et l'enregistrement en cours sont gardés dans un fichier JSON, `schedule.json`, dans le dossier de données de SyncScreen. Ils survivent à un redémarrage.

Si ce fichier est illisible, il est renommé `schedule.json.bad`. Le planning repart vide et l'erreur est affichée.

## Pour les développeurs

Le module est `syncscreen.schedule`. Il n'utilise que la bibliothèque standard.

```python
from syncscreen.schedule import Scheduler

scheduler = Scheduler(room, data_dir / "schedule.json")
scheduler.start()
entry = scheduler.add({"start": "2026-12-07T09:00", "duration": 1800})
scheduler.update(entry["id"], {"duration": 3600})
scheduler.list()          # programmations, la prochaine d'abord
scheduler.next_runs(5)    # prochains passages, répétitions dépliées
scheduler.state()         # tout ce que l'interface affiche
scheduler.remove(entry["id"])
scheduler.close()
```

Une programmation invalide lève `ValueError`. Un identifiant inconnu lève `UnknownEntry`, qui est aussi une `ValueError`.
