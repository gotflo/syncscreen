"""Fast path: common commands understood in code, without any model."""
from __future__ import annotations

import pytest

from syncscreen.ai import fastpath
from syncscreen.ai.evaluate import DemoRoom, lab_layout
from syncscreen.ai.fastpath import Intent, language, match, yes_or_no

SIM, EEG = "10.0.0.2:5000", "10.0.0.3:5000"


@pytest.fixture
def state():
    return DemoRoom(lab_layout()).state()


@pytest.mark.parametrize("text, intent", [
    ("Démarre l'enregistrement", Intent("start_recording")),
    ("lance l'enregistrement s'il te plaît", Intent("start_recording")),
    ("OK, start recording now", Intent("start_recording")),
    ("Arrête l'enregistrement", Intent("stop_recording")),
    ("stop", Intent("stop_recording")),
    ("Où en est l'enregistrement ?", Intent("get_state")),
    ("Quels postes sont connectés ?", Intent("get_state")),
    ("which stations are connected?", Intent("get_state")),
    ("Lance un test de synchro", Intent("run_sync_test")),
    ("run a sync test", Intent("run_sync_test")),
    ("Pose un marqueur début de la tâche", Intent("add_marker", {"label": "début de la tâche"})),
    ("Add a marker: participant takes a break", Intent("add_marker", {"label": "participant takes a break"})),
    ("marqueur", Intent("add_marker", {"label": "marker"})),
    ("Démarre sans le PC EEG", Intent("start_recording", {"exclude": [EEG]})),
    ("Start the recording without the EEG PC", Intent("start_recording", {"exclude": [EEG]})),
    ("lance l'enregistrement sans le PC 2 et le PC EEG", Intent("start_recording", {"exclude": [SIM, EEG]})),
    ("Ajoute le PC 192.168.1.40", Intent("add_station", {"address": "192.168.1.40"})),
    ("add the computer at 192.168.1.40:5001", Intent("add_station", {"address": "192.168.1.40:5001"})),
    ("Montre le PC 2", Intent("show_source", {"source": SIM})),
    ("Montre le PC du simulateur", Intent("show_source", {"source": SIM})),
    ("affiche le PC deux", Intent("show_source", {"source": SIM})),
    ("passe sur ce PC", Intent("show_source", {"source": "local"})),
    ("Affiche l'écran 2 de ce PC", Intent("show_source", {"source": "local#2"})),
    ("affiche l'écran principal du PC 2", Intent("show_source", {"source": f"{SIM}#1"})),
    ("montre le deuxième écran du simulateur", Intent("show_source", {"source": f"{SIM}#2"})),
    ("Show screen 2 of PC-SIM", Intent("show_source", {"source": f"{SIM}#2"})),
    ("show the second screen of this PC", Intent("show_source", {"source": "local#2"})),
    ("switch to the EEG PC", Intent("show_source", {"source": EEG})),
    ("Remove screen 2 of the simulator PC from the recording",
     Intent("set_screens", {"station": SIM, "screens": [2], "mode": "remove"})),
    ("Retire l'écran 2 du PC simulateur", Intent("set_screens", {"station": SIM, "screens": [2], "mode": "remove"})),
    ("enlève l'écran principal du simulateur",
     Intent("set_screens", {"station": SIM, "screens": [1], "mode": "remove"})),
    ("Ajoute l'écran 2 de ce PC", Intent("set_screens", {"station": "local", "screens": [2], "mode": "add"})),
    ("add the second screen of PC 2 to the recording",
     Intent("set_screens", {"station": SIM, "screens": [2], "mode": "add"})),
])
def test_common_commands(state, text, intent):
    assert match(text, state) == intent


@pytest.mark.parametrize("text", [
    "Démarre l'enregistrement avec les deux écrans du PC 2",  # screens: the model
    "Démarre sans le PC EEG et affiche d'abord le simulateur",
    "start without it",                                        # nothing failed before
    "Switch to the EEG PC and add a marker baseline",          # two actions
    "Pose un marqueur quand l'alarme sonne",                   # not now
    "add a marker when the participant finishes",
    "montre-moi ce que fait le PC 2",                          # a question about the screen
    "montre le PC 7",                                          # unknown station
    "affiche l'écran 3 du PC 2",                               # unknown screen
    "Retire l'écran 1",                                        # which PC: the model
    "Remove screen 9 of PC-SIM",                               # unknown screen
    "ajoute l'écran 2",
    "Programme un enregistrement demain à 9 h",
    "Retire le PC EEG de la régie",
    "bonjour",
])
def test_everything_else_goes_to_the_model(state, text):
    assert match(text, state) is None


def test_start_without_the_station_that_failed(state):
    assert match("OK, start without it", state, [EEG]) == Intent("start_recording", {"exclude": [EEG]})
    assert match("démarre sans lui", state, [EEG, SIM]) == Intent("start_recording", {"exclude": [EEG, SIM]})


def test_language():
    assert language("Montre le PC 2") == "fr"
    assert language("Show screen 2 of PC-SIM") == "en"
    assert language("écran") == "fr"
    assert language("PC-SIM", default="en") == "en"


@pytest.mark.parametrize("text, answer", [
    ("oui", True), ("Oui, vas-y", True), ("yes please", True), ("OK", True), ("d'accord", True),
    ("non", False), ("No, wait", False), ("annule", False), ("pas maintenant", False),
    ("montre le PC 2", None), ("nothing", None),
])
def test_yes_or_no(text, answer):
    assert yes_or_no(text) is answer


def test_replies(state):
    assert fastpath.question("stop_recording", {}, state, "fr").startswith("Confirmer l'arrêt")
    assert fastpath.question("remove_station", {"station": EEG}, state, "en") == (
        "Remove PC-EEG from the control room? Answer yes or no.")
    assert fastpath.done_text("add_marker", {"label": "pause"}, state, "fr") == "Marqueur « pause » ajouté."
    assert fastpath.done_text("show_source", {}, state, "en").startswith("Now showing STUDIO screen 1")
    assert "PC-EEG" in fastpath.state_summary(state, "fr")
    assert fastpath.error_text("x", "en") == "I could not do it: x"
    assert fastpath.unavailable_text(["PC-EEG"], "fr").endswith(
        "Dis « démarre sans PC-EEG » pour continuer sans ce poste.")
    assert fastpath.done_text("start_recording", {"exclude": [EEG]}, state, "en").startswith(
        "Recording started without PC-EEG.")
    assert fastpath.cancelled_text("fr") == "D'accord, je ne fais rien."
    removed = {"station": SIM, "screens": [2], "mode": "remove"}
    assert fastpath.done_text("set_screens", removed, state, "fr") == "Écran 2 de PC-SIM retiré de l'enregistrement."
    assert fastpath.done_text("set_screens", {**removed, "mode": "add"}, state, "en") == (
        "Screen 2 of PC-SIM added to the recording.")
