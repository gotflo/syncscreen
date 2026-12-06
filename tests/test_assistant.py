"""The assistant's tool loop, with a scripted provider (no network, no cost)."""
from __future__ import annotations

import pytest

from ai_fakes import JPEG, FakeRoom, FakeScheduler, ScriptedProvider
from syncscreen import assistant as assistant_module
from syncscreen.ai import providers, voice
from syncscreen.ai.providers import AssistantUnavailable, Call, Reply
from syncscreen.assistant import MAX_STEPS, Assistant, system_prompt, with_time


def calls(*items):
    return Reply("", [Call(f"c{n}", name, args) for n, (name, args) in enumerate(items, start=1)], "tool_use")


def say(text, stop="end_turn"):
    return Reply(text, [], stop)


@pytest.fixture
def room():
    return FakeRoom()


def test_tool_call_switches_and_answers(room):
    provider = ScriptedProvider([calls(("show_source", {"source": "PC-SIM"})), say("Showing PC-SIM.")])
    answer = Assistant(room, provider=provider).ask("on passe au simulateur maintenant")
    assert room.shown == "10.0.0.2:5000#1"
    assert answer == {"reply": "Showing PC-SIM.", "stop_reason": "end_turn", "handled_by": "model",
                      "actions": [{"tool": "show_source", "ok": True, "summary": "showed PC-SIM",
                                   "params": {"source": "10.0.0.2:5000#1", "name": "PC-SIM"}}]}
    tool_turn = provider.sent[1]["history"][-1]
    assert tool_turn["role"] == "tool" and tool_turn["results"][0].call_id == "c1"
    assert tool_turn["results"][0].text == "Now showing PC-SIM."


def test_several_calls_in_one_turn(room):
    provider = ScriptedProvider([calls(("start_recording", {}), ("add_marker", {"label": "start"})), say("Done.")])
    answer = Assistant(room, provider=provider).ask("start and mark")
    assert [a["summary"] for a in answer["actions"]] == ["started the recording", "marker: start"]
    assert [c[0] for c in room.calls] == ["start", "mark"]


def test_tool_error_is_reported_to_the_model(room):
    provider = ScriptedProvider([calls(("show_source", {"source": "nowhere"})), say("No such station.")])
    answer = Assistant(room, provider=provider).ask("show nowhere")
    assert answer["actions"][0]["ok"] is False
    result = provider.sent[1]["history"][-1]["results"][0]
    assert result.is_error is True and result.text.startswith("Error: Unknown or ambiguous station")


def test_unreadable_arguments_are_not_run(room):
    provider = ScriptedProvider([Reply("", [Call("c1", "stop_recording", {}, error="bad JSON")], "tool_use"),
                                 say("Sorry.")])
    answer = Assistant(room, provider=provider, fast_path=False).ask("stop")
    assert answer["actions"] == [{"tool": "stop_recording", "ok": False, "summary": "bad JSON", "code": None,
                                  "params": {}}]
    assert room.calls == []


def test_refusal_stops_the_loop(room):
    answer = Assistant(room, provider=ScriptedProvider([say("", "refusal")])).ask("something")
    assert answer["stop_reason"] == "refusal"
    assert "declined" in answer["reply"]


def test_cut_answer_does_not_run_its_calls(room):
    cut = Reply("Starting", [Call("c1", "start_recording", {})], "max_tokens")
    provider = ScriptedProvider([cut, say("ok")])
    assistant = Assistant(room, provider=provider, fast_path=False)
    answer = assistant.ask("start")
    assert answer["stop_reason"] == "max_tokens" and room.calls == []
    assistant.ask("again")
    assert provider.sent[1]["history"][1] == {"role": "assistant", "text": "Starting", "calls": [], "raw": None}


def test_pause_turn_continues(room):
    provider = ScriptedProvider([say("", "pause_turn"), say("Finished.")])
    assert Assistant(room, provider=provider).ask("go")["reply"] == "Finished."
    assert len(provider.sent) == 2


def test_too_many_steps(room):
    provider = ScriptedProvider([calls(("get_state", {}))] * MAX_STEPS + [say("late")])
    assistant = Assistant(room, provider=provider)
    answer = assistant.ask("loop")
    assert answer["reply"] == "I stopped after too many steps."
    assert len(provider.sent) == MAX_STEPS and len(answer["actions"]) == MAX_STEPS
    assert assistant._history[-1]["role"] == "assistant"


def test_images_are_dropped_after_the_request(room):
    provider = ScriptedProvider([calls(("look_at_screen", {"station": "this pc"})), say("A test pattern."),
                                 say("Still here.")])
    assistant = Assistant(room, provider=provider)
    assistant.ask("what is on my screen?")
    assert provider.sent[1]["history"][-1]["results"][0].image == JPEG
    assistant.ask("and now?")
    old = provider.sent[2]["history"][2]["results"][0]
    assert old.image is None and "no longer attached" in old.text


def test_history_is_kept_and_reset(room):
    provider = ScriptedProvider([say("Hello."), say("Still here."), say("New.")])
    assistant = Assistant(room, provider=provider)
    assistant.ask("hi")
    assistant.ask("are you there?")
    assert [t["role"] for t in provider.sent[1]["history"]] == ["user", "assistant", "user"]
    assistant.reset()
    assistant.ask("again")
    assert len(provider.sent[2]["history"]) == 1


def test_history_is_trimmed_before_a_user_message(room, monkeypatch):
    monkeypatch.setattr(assistant_module, "MAX_HISTORY_TURNS", 6)
    provider = ScriptedProvider([calls(("get_state", {})), say("ok")] * 4)
    assistant = Assistant(room, provider=provider)
    for n in range(4):
        assistant.ask(f"question {n}")
    assert len(assistant._history) <= 6 and assistant._history[0]["role"] == "user"


def test_empty_message_is_refused(room):
    with pytest.raises(ValueError):
        Assistant(room, provider=ScriptedProvider([])).ask("   ")


def test_stable_system_prompt_and_time_with_the_message(room):
    provider = ScriptedProvider([say("ok"), say("ok")], vision=False)
    assistant = Assistant(room, provider=provider)
    assistant.ask("hi")
    assistant.ask("again")
    first, second = provider.sent
    assert first["system"] == second["system"] == system_prompt(False)  # same prefix: cached by the server
    assert "cannot see images" in first["system"] and "Current local time" not in first["system"]
    assert first["history"][0]["text"].startswith("hi\n\n(Current local time: ")
    assert second["history"][0] == first["history"][0]
    assert "look_at_screen only when" in system_prompt(True)
    assert with_time("x", "2026-12-06 10:00") == "x\n\n(Current local time: 2026-12-06 10:00.)"


def test_schedule_tools_are_offered_with_a_scheduler(room):
    provider = ScriptedProvider([say("ok"), say("ok")])
    Assistant(room, provider=provider).ask("hi")
    assert "schedule_recording" not in [t["name"] for t in provider.sent[0]["tools"]]
    scheduled = Assistant(room, FakeScheduler(), provider=provider)
    scheduled.ask("hi")
    assert "schedule_recording" in [t["name"] for t in provider.sent[1]["tools"]]


def test_status_and_tool_calls_for_external_agents(room):
    assistant = Assistant(room, FakeScheduler(), provider=ScriptedProvider([]))
    status = assistant.status()
    assert status["available"] is True and status["model"] == "fake-model" and status["privacy"] == "local"
    assert "cancel_schedule" in status["tools"] and status["voice"]["engine"] == "faster-whisper"
    assert [t["name"] for t in assistant.tool_specs()][0] == "get_state"
    assert assistant.call_tool("look_at_screen", {"station": "2"})["media_type"] == "image/jpeg"
    assert assistant.call_tool("stop_recording", {})["ok"] is False


def test_no_model_available(room, monkeypatch):
    attempts = []

    def none(env=None):
        attempts.append(1)
        raise providers.ProviderUnavailable("No AI model is available.")

    monkeypatch.setattr(assistant_module, "select_provider", none)
    assistant = Assistant(room, env={})
    status = assistant.status()
    assert status["available"] is False and "No AI model" in status["error"]
    with pytest.raises(AssistantUnavailable):
        assistant.ask("hi")
    assert len(attempts) == 1  # the failed detection is not repeated at once
    monkeypatch.setattr(assistant_module, "RETRY_DETECTION_AFTER", 0.0)
    with pytest.raises(AssistantUnavailable):
        assistant.ask("hi")
    assert len(attempts) == 2


def test_provider_is_detected_once(room, monkeypatch):
    found = []
    provider = ScriptedProvider([say("one"), say("two")])

    def detect(env=None):
        found.append(env)
        return provider

    monkeypatch.setattr(assistant_module, "select_provider", detect)
    assistant = Assistant(room, env={"SYNCSCREEN_AI_PROVIDER": "auto"})
    assistant.ask("a")
    assistant.ask("b")
    assert found == [{"SYNCSCREEN_AI_PROVIDER": "auto"}]


def test_voice_command(room, monkeypatch):
    heard = []

    def fake_transcribe(audio, language=None, *, model=None, env=None):
        heard.append((audio, language))
        return "montre le PC 2" if audio else ""

    monkeypatch.setattr(voice, "transcribe", fake_transcribe)
    provider = ScriptedProvider([])
    assistant = Assistant(room, provider=provider)
    answer = assistant.ask_audio(b"RIFF....WAVE", "fr-FR")
    assert answer["transcript"] == "montre le PC 2" and answer["reply"] == "PC-SIM est affiché."
    assert answer["handled_by"] == "fast_path" and provider.sent == []  # no model needed
    assert heard == [(b"RIFF....WAVE", "fr-FR")]
    silent = assistant.ask_audio(b"", "fr")
    assert silent["stop_reason"] == "no_speech" and silent["transcript"] == ""


# --- fast path and confirmations ------------------------------------------------------


def no_model():
    return {"SYNCSCREEN_AI_PROVIDER": "off"}


def test_fast_path_works_without_a_model(room):
    assistant = Assistant(room, env=no_model())
    answer = assistant.ask("Démarre l'enregistrement")
    assert answer["handled_by"] == "fast_path" and answer["reply"].startswith("Enregistrement démarré")
    assert answer["actions"] == [{"tool": "start_recording", "ok": True, "summary": "started the recording",
                                  "params": {}}]
    assert assistant.ask("add a marker: break")["reply"] == "Marker 'break' added."
    assert [c[0] for c in room.calls] == ["start", "mark"]
    failed = assistant.ask("lance un test de synchro", "fr")  # no error from the room here: it records
    assert failed["handled_by"] == "fast_path"
    with pytest.raises(AssistantUnavailable, match="off"):
        assistant.ask("explique-moi la synchronisation")


def test_fast_path_errors_are_explained(room):
    answer = Assistant(room, env=no_model()).ask("pose un marqueur pause")
    assert answer["actions"][0]["ok"] is False
    assert answer["reply"] == "Je n'ai pas pu le faire : Markers need a recording in progress"


def test_fast_path_can_be_turned_off(room):
    provider = ScriptedProvider([say("Model answer.")])
    assistant = Assistant(room, provider=provider, env={"SYNCSCREEN_AI_FAST_PATH": "0"})
    assert assistant.fast_path is False and assistant.status()["fast_path"] is False
    assert assistant.ask("Démarre l'enregistrement")["handled_by"] == "model"
    assert room.calls == []


def test_stop_asks_first_then_runs_on_yes(room):
    room.start()
    room.calls.clear()
    assistant = Assistant(room, env=no_model())
    asked = assistant.ask("Arrête l'enregistrement")
    assert asked["confirm"] == {"tool": "stop_recording",
                                "question": "Confirmer l'arrêt de l'enregistrement ? Réponds oui ou non."}
    assert asked["reply"] == asked["confirm"]["question"] and room.calls == []
    assert assistant.status()["pending_confirmation"]["tool"] == "stop_recording"
    done = assistant.ask("oui")
    assert done["handled_by"] == "confirmation" and done["stop_reason"] == "confirmed"
    assert done["actions"] == [{"tool": "stop_recording", "ok": True, "summary": "stopped the recording",
                                "params": {}}]
    assert room.calls == [("stop",)] and assistant.status()["pending_confirmation"] is None


def test_no_cancels_and_another_request_drops_the_question(room):
    room.start()
    assistant = Assistant(room, env=no_model())
    assistant.ask("stop the recording", "en")
    cancelled = assistant.ask("no")
    assert cancelled["reply"] == "OK, nothing was done." and cancelled["stop_reason"] == "cancelled"
    assistant.ask("arrête")
    assert assistant.ask("montre le PC 2")["handled_by"] == "fast_path"
    assert [c[0] for c in room.calls] == ["start", "switch"]
    with pytest.raises(AssistantUnavailable):
        assistant.ask("oui")  # nothing to confirm any more: it goes to the model


def test_buttons_answer_the_question(room):
    room.start()
    assistant = Assistant(room, env=no_model())
    assistant.ask("stop")
    assert assistant.confirm(True, "en")["actions"][0]["tool"] == "stop_recording"


def test_stop_without_a_recording_is_not_confirmed(room):
    answer = Assistant(room, env=no_model()).ask("arrête l'enregistrement")
    assert "confirm" not in answer and answer["actions"][0]["ok"] is False
    assert "No recording in progress" in answer["reply"]


def test_the_model_asks_through_syncscreen(room):
    room.start()
    room.calls.clear()
    provider = ScriptedProvider([calls(("remove_station", {"station": "simulateur"}), ("add_marker", {"label": "x"}))])
    assistant = Assistant(room, provider=provider)
    asked = assistant.ask("enlève le PC du simulateur de la régie")
    assert asked["handled_by"] == "model" and asked["stop_reason"] == "confirm"
    assert asked["confirm"]["question"] == "Confirmer : retirer PC-SIM de la régie ? Réponds oui ou non."
    assert room.calls == [] and len(provider.sent) == 1
    done = assistant.ask("oui")
    assert room.calls == [("remove", "10.0.0.2:5000")] and done["reply"] == "PC-SIM est retiré de la régie."
    history = assistant._history
    results = next(t for t in history if t["role"] == "tool")["results"]
    assert "asked the user to confirm" in results[0].text
    assert results[1].is_error and "Not run" in results[1].text
    assert [t["role"] for t in history] == ["user", "assistant", "tool", "assistant", "user", "assistant"]


def test_a_wrong_station_is_told_to_the_model_before_any_question(room):
    provider = ScriptedProvider([calls(("remove_station", {"station": "PC 9"})), say("There is no PC 9.")])
    answer = Assistant(room, provider=provider).ask("retire le PC 9")
    assert "confirm" not in answer and answer["actions"][0]["ok"] is False
    assert provider.sent[1]["history"][-1]["results"][0].text.startswith("Error: Unknown or ambiguous station")


def test_a_station_that_cannot_start_and_going_on_without_it(room):
    room.unavailable = ["10.0.0.2:5000"]
    assistant = Assistant(room, env=no_model())
    failed = assistant.ask("start recording")
    assert failed["actions"][0]["ok"] is False
    assert failed["reply"] == ("The recording did not start: PC-SIM cannot record. "
                               "Say 'start without PC-SIM' to go on without it.")
    started = assistant.ask("OK, start without it")
    assert started["reply"].startswith("Recording started without PC-SIM.")
    assert room.calls[-1] == ("start", None, ["10.0.0.2:5000"])


def test_language_of_the_question(room):
    room.start()
    assert Assistant(room, env=no_model()).ask("stop", "en-CA")["reply"] == "Stop the recording? Answer yes or no."
