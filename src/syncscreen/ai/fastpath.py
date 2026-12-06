"""Fast path: the most common commands, understood in code without any model.

"démarre l'enregistrement", "montre le PC 2", "affiche l'écran 2 de ce PC",
"pose un marqueur début de la tâche", "arrête", "état", "test de synchro",
"ajoute le PC 192.168.1.40", "démarre sans le PC EEG", "retire l'écran 2 du
PC simulateur", and their English
forms. They answer in a few milliseconds, work offline and work even when
no language model is installed. Anything else, or anything
ambiguous, goes to the model: the patterns only accept whole, simple
sentences.

This module also holds the short replies of the fast path and of the
confirmation step, in French and in English.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from syncscreen.ai.tools import resolve_source, resolve_station, screen_index, source_label, station_name, words

FR_HINTS = {"le", "la", "les", "du", "de", "des", "un", "une", "et", "l", "d", "montre", "affiche", "arrete",
            "demarre", "enregistrement", "ecran", "ecrans", "marqueur", "pose", "ajoute", "lance", "oui", "non",
            "programme", "annule", "retire", "quel", "quels", "est", "ce", "sur", "pendant", "demain", "pour",
            "avec", "sans", "tous", "jours", "semaine", "heure", "h", "qu", "il", "y", "a", "poste", "etat",
            "passe", "bascule", "commence", "enregistre", "je", "tu", "moi", "merci", "maintenant"}
EN_HINTS = {"the", "show", "start", "recording", "screen", "screens", "marker", "add", "please", "yes",
            "schedule", "cancel", "remove", "what", "is", "this", "with", "without", "every", "tomorrow", "for",
            "of", "on", "display", "switch", "to", "record", "now", "state", "status", "run", "test", "i", "you",
            "thanks", "both", "only", "day", "days", "weekday", "weekdays", "at", "minutes", "hour", "no",
            "nope", "yep", "sure", "wait"}

YES = ("oui", "yes", "ok", "okay", "d accord", "daccord", "confirme", "confirmer", "je confirme", "vas y",
       "go", "yep", "ouais", "bien sur", "sure", "confirm", "affirmatif", "c est bon", "valide")
NO = ("non", "no", "annule", "annuler", "cancel", "pas maintenant", "not now", "laisse tomber", "nope",
      "surtout pas", "attends", "wait")

# Words that make a marker request conditional or compound: left to the model.
_LATER = {"quand", "when", "puis", "then", "si", "if", "apres", "after", "dans", "in", "chaque", "every",
          "toutes", "lorsque", "once"}
_POLITE = re.compile(r"\b(?:s il (?:te|vous) plait|stp|svp|please|merci|thanks)\b")
_LEAD = re.compile(r"^(?:ok |okay |bon |alors |hey |syncscreen )+")


@dataclass
class Intent:
    tool: str
    args: dict[str, Any] = field(default_factory=dict)


def language(text: str, default: str = "fr") -> str:
    """'fr' or 'en' from the words of a message (French wins ties)."""
    tokens = words(text)
    french = sum(t in FR_HINTS for t in tokens) + (2 if re.search(r"[éèêàçùâîôû]", text.lower()) else 0)
    english = sum(t in EN_HINTS for t in tokens)
    if english > french:
        return "en"
    if french > english:
        return "fr"
    return default


def yes_or_no(text: str) -> bool | None:
    plain = " ".join(words(text))
    for word in NO:
        if plain == word or plain.startswith(word + " "):
            return False
    for word in YES:
        if plain == word or plain.startswith(word + " "):
            return True
    return None


def _clean(text: str) -> str:
    plain = " ".join(words(text))
    plain = _POLITE.sub(" ", plain)
    plain = _LEAD.sub("", " ".join(plain.split()))
    return " ".join(plain.split())


_START = re.compile(r"(?:demarre|demarrer|demarrez|lance|lancer|lancez|commence|commencer|start|begin)"
                    r"(?: (?:l|un|le|the|a))?(?: (?:enregistrement|recording|capture|record))?"
                    r"(?: (?:maintenant|now|tout|everything))?|(?:enregistre|record)(?: (?:maintenant|now))?")
_START_WITHOUT = re.compile(r"(?:demarre|demarrer|demarrez|lance|lancer|lancez|commence|commencer|start|begin|"
                            r"enregistre|record)(?: (?:l|un|le|the|a))?(?: (?:enregistrement|recording|capture))?"
                            r"(?: (?:quand meme|anyway|alors|then))? (?:sans|without) (?P<who>.+)")
_PRONOUNS = {"lui", "elle", "eux", "elles", "celui la", "celle la", "ceux la", "it", "them", "that one", "those"}
_STOP = re.compile(r"(?:arrete|arreter|arretez|stop|stoppe|stopper|termine|terminer|finish|end)"
                   r"(?: (?:l|le|the|a))?(?: (?:enregistrement|recording|capture|tout|everything))?"
                   r"(?: (?:maintenant|now))?|fin (?:de l )?enregistrement")
_STATE = re.compile(r"etat|statut|status|state|ou en est on|ou en est l enregistrement|where are we"
                    r"|quel est l etat(?: de la session)?|what is the state(?: of the session)?"
                    r"|what s the status|quels (?:sont les )?(?:postes|pc|ordinateurs)(?: sont)? connectes"
                    r"|(?:liste|list)(?: des| les| the)? (?:postes|stations|pc)"
                    r"|which (?:stations|computers|pcs) are connected")
_SYNC = re.compile(r"(?:(?:lance|fais|run|start|do) )?(?:un |une |a )?"
                   r"(?:test|mire) (?:de )?(?:la )?(?:synchro|synchronisation|sync|synchronization)"
                   r"|(?:(?:run|start|do) )?(?:a )?sync(?:hronization)? test")
_SHOW = re.compile(r"(?:montre|montrer|montrez|affiche|afficher|affichez|passe sur|passe a|bascule sur|"
                   r"bascule vers|bascule a|show|display|switch to|go to|cut to) (?P<target>.+)")
_SCREEN_OF = [
    re.compile(r"(?:l |le )?(?P<screen>(?:ecran \w+)|(?:\w+ ecran)) (?:du|de|de l|d) (?P<station>.+)"),
    re.compile(r"(?:the )?(?P<screen>(?:screen \w+)|(?:\w+ screen)) (?:of|on) (?P<station>.+)"),
    re.compile(r"(?P<station>.+?) (?P<screen>(?:ecran|screen) \w+)"),
]
# "retire l'écran 2 du PC simulateur", "add screen 2 of PC 2 to the recording": one screen of a
# named station. Without a station, the sentence goes to the model.
_SCREEN_CHANGE = re.compile(r"(?P<verb>retire|retirer|retirez|enleve|enlever|enlevez|remove|drop|"
                            r"ajoute|ajouter|ajoutez|add) (?P<target>.+?)"
                            r"(?: (?:de l enregistrement|a l enregistrement|from the recording|to the recording))?")
_REMOVE_VERBS = {"retire", "retirer", "retirez", "enleve", "enlever", "enlevez", "remove", "drop"}
_ADD = re.compile(r"^\s*(?:ajoute|ajouter|ajoutez|add|connecte|connect)\s+(?:(?:le|un|the|a)\s+)?"
                  r"(?:(?:pc|poste|ordinateur|computer|station|machine)\s+)?"
                  r"(?:(?:at|a l'adresse|à l'adresse|a|à|en|ip)\s+)?"
                  r"(?P<address>\d{1,3}(?:\.\d{1,3}){3}(?::\d{1,5})?)\s*[.!]?\s*$", re.IGNORECASE)
_MARK = re.compile(r"^\s*(?:(?:pose|poser|posez|ajoute|ajouter|ajoutez|mets|mettre|place|add|put|drop|set)\s+)?"
                   r"(?:(?:un|une|a|an)\s+)?(?:marqueur|marker|rep[eè]re)\b\s*[:,\-–]?\s*(?P<label>.*?)\s*[.!]?\s*$",
                   re.IGNORECASE)


def _show(target: str, state: dict[str, Any]) -> Intent | None:
    for pattern in _SCREEN_OF:
        found = pattern.fullmatch(target)
        if found:
            screen = found.group("screen").replace("ecran", "").replace("screen", "").strip()
            try:
                source = resolve_source(state, found.group("station"), screen)
            except ValueError:
                return None
            return Intent("show_source", {"source": source})
    try:
        source = resolve_source(state, target)
    except ValueError:
        return None
    return Intent("show_source", {"source": source})


def _screen_change(verb: str, target: str, state: dict[str, Any]) -> Intent | None:
    for pattern in _SCREEN_OF[:2]:  # "screen 2 of X" only: the station must be named
        found = pattern.fullmatch(target)
        if found:
            try:
                station = resolve_station(state, found.group("station"))
                screen = screen_index(state, station, found.group("screen"))
            except ValueError:
                return None
            mode = "remove" if verb in _REMOVE_VERBS else "add"
            return Intent("set_screens", {"station": station, "screens": [screen], "mode": mode})
    return None


def _start_without(who: str, state: dict[str, Any], unavailable: list[str] | None) -> Intent | None:
    if who in _PRONOUNS:  # "démarre sans lui", after a station could not start
        return Intent("start_recording", {"exclude": list(unavailable)}) if unavailable else None
    try:
        exclude = [resolve_station(state, part) for part in re.split(r" et | and ", who) if part.strip()]
    except ValueError:
        return None
    return Intent("start_recording", {"exclude": exclude})


def match(text: str, state: dict[str, Any], unavailable: list[str] | None = None) -> Intent | None:
    """The intent of a simple command, or None to let the model handle it.
    ``unavailable``: stations that could not start just before ("start without it")."""
    raw = str(text or "").strip()
    plain = _clean(raw)
    if not plain or len(plain) > 120:
        return None
    if _START.fullmatch(plain):
        return Intent("start_recording")
    without = _START_WITHOUT.fullmatch(plain)
    if without:
        return _start_without(without.group("who"), state, unavailable)
    if _STOP.fullmatch(plain):
        return Intent("stop_recording")
    if _STATE.fullmatch(plain):
        return Intent("get_state")
    if _SYNC.fullmatch(plain):
        return Intent("run_sync_test")
    added = _ADD.match(" ".join(raw.replace("’", "'").split()))
    if added:
        return Intent("add_station", {"address": added.group("address")})
    marker = _MARK.match(" ".join(raw.split()))
    if marker:
        label = marker.group("label").strip(" \"'«»“”")
        if set(words(label)) & _LATER:
            return None  # "add a marker when the alarm rings": not now, let the model handle it
        return Intent("add_marker", {"label": label or "marker"})
    changed = _SCREEN_CHANGE.fullmatch(plain)
    if changed:
        intent = _screen_change(changed.group("verb"), changed.group("target"), state)
        if intent:
            return intent
    shown = _SHOW.fullmatch(plain)
    return _show(shown.group("target"), state) if shown else None


# --- replies ---------------------------------------------------------------------------

_STATUS_FR = {"ready": "prêt", "recording": "en cours", "unreachable": "injoignable", "connecting": "connexion",
              "error": "erreur", "key_refused": "clé différente"}
_SESSION_FR = {"stopping": "arrêt en cours", "downloading": "récupération des vidéos",
               "assembling": "assemblage de la vidéo", "done": "vidéo prête", "failed": "échec de l'assemblage"}


def _fr(label: str, lang: str) -> str:
    """Screen labels come from the control room in English ("PC-A screen 2")."""
    return label.replace(" screen ", " écran ") if lang == "fr" else label


def _session_text(state: dict[str, Any], lang: str) -> str:
    session = state.get("session") or {}
    if session.get("state") in ("starting", "recording"):
        seconds = int(float(session.get("duration") or 0))
        length = f"{seconds // 60} min {seconds % 60:02d} s"
        return f"enregistrement en cours depuis {length}" if lang == "fr" else f"recording for {length}"
    if session.get("state"):
        state_name = session["state"]
        return f"séance : {_SESSION_FR.get(state_name, state_name)}" if lang == "fr" else f"session {state_name}"
    return "aucun enregistrement" if lang == "fr" else "not recording"


def state_summary(state: dict[str, Any], lang: str) -> str:
    stations = state.get("stations") or []
    def status(s: dict[str, Any]) -> str:
        value = str(s.get("status"))
        return _STATUS_FR.get(value, value) if lang == "fr" else value

    listed = ", ".join(f"{n}. {s.get('name')} ({status(s)})" for n, s in enumerate(stations, start=1))
    shown = _fr(source_label(state, state.get("shown")), lang)
    if lang == "fr":
        return f"{len(stations)} poste(s) : {listed}. Affiché : {shown}. État : {_session_text(state, lang)}."
    return f"{len(stations)} station(s): {listed}. Shown: {shown}. State: {_session_text(state, lang)}."


def done_text(tool: str, args: dict[str, Any], state: dict[str, Any], lang: str) -> str:
    """Short reply after the fast path or a confirmation ran a tool. ``state`` is read after the action."""
    fr = lang == "fr"
    shown = _fr(source_label(state, state.get("shown")), lang)
    if tool == "start_recording":
        left = ", ".join(station_name(state, x) for x in args.get("exclude") or [])
        if left:
            return (f"Enregistrement démarré sans {left}. Affiché : {shown}." if fr
                    else f"Recording started without {left}. Shown: {shown}.")
        return f"Enregistrement démarré. Affiché : {shown}." if fr else f"Recording started. Shown: {shown}."
    if tool == "stop_recording":
        return ("Enregistrement arrêté. La vidéo finale est en cours d'assemblage." if fr
                else "Recording stopped. The final video is being assembled.")
    if tool == "show_source":
        return f"{shown} est affiché." if fr else f"Now showing {shown}."
    if tool == "add_marker":
        return f"Marqueur « {args.get('label')} » ajouté." if fr else f"Marker '{args.get('label')}' added."
    if tool == "run_sync_test":
        return ("Test de synchronisation lancé. Le résultat sera mesuré après l'arrêt." if fr
                else "Synchronization test started. The result is measured after the recording.")
    if tool == "add_station":
        return (f"Poste {args.get('address')} ajouté à la régie." if fr
                else f"Station {args.get('address')} added to the control room.")
    if tool == "remove_station":
        name = args.get("name") or args.get("station")
        return f"{name} est retiré de la régie." if fr else f"{name} was removed from the control room."
    if tool == "get_state":
        return state_summary(state, lang)
    if tool == "set_screens" and args.get("mode") in ("add", "remove") and len(args.get("screens") or []) == 1:
        name, screen = station_name(state, args["station"]), args["screens"][0]
        if args["mode"] == "remove":
            return (f"Écran {screen} de {name} retiré de l'enregistrement." if fr
                    else f"Screen {screen} of {name} removed from the recording.")
        return (f"Écran {screen} de {name} ajouté à l'enregistrement." if fr
                else f"Screen {screen} of {name} added to the recording.")
    return "C'est fait." if fr else "Done."


def unavailable_text(names: list[str], lang: str) -> str:
    """A station cannot record: nothing started, and the way to go on without it."""
    listed = ", ".join(names)
    if lang == "fr":
        return (f"L'enregistrement n'a pas démarré : {listed} ne peut pas enregistrer. "
                f"Dis « démarre sans {names[0]} » pour continuer sans ce poste.")
    return (f"The recording did not start: {listed} cannot record. "
            f"Say 'start without {names[0]}' to go on without it.")


def error_text(error: str, lang: str) -> str:
    return f"Je n'ai pas pu le faire : {error}" if lang == "fr" else f"I could not do it: {error}"


def question(tool: str, args: dict[str, Any], state: dict[str, Any], lang: str) -> str:
    fr = lang == "fr"
    if tool == "stop_recording":
        return ("Confirmer l'arrêt de l'enregistrement ? Réponds oui ou non." if fr
                else "Stop the recording? Answer yes or no.")
    if tool == "remove_station":
        name = args.get("name") or station_name(state, str(args.get("station")))
        return (f"Confirmer : retirer {name} de la régie ? Réponds oui ou non." if fr
                else f"Remove {name} from the control room? Answer yes or no.")
    return "Confirmer ? Réponds oui ou non." if fr else "Confirm? Answer yes or no."


def cancelled_text(lang: str) -> str:
    return "D'accord, je ne fais rien." if lang == "fr" else "OK, nothing was done."
