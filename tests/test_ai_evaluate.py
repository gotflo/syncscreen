"""Feasibility check: the cases, the demo room, and the runner (no model)."""
from __future__ import annotations

import json

import pytest

from ai_fakes import FakeHttp
from syncscreen.ai import evaluate
from syncscreen.ai.evaluate import CASES, DemoRoom, ReferenceProvider, lab_layout, run_all, run_case
from syncscreen.ai.providers import OllamaProvider


def test_cases_cover_both_languages_and_every_tool_family():
    assert len(CASES) >= 20 and len({c.id for c in CASES}) == len(CASES)
    assert {c.lang for c in CASES} == {"fr", "en"}
    used = {tool for c in CASES for steps in c.reference.values() for step in steps for tool, _ in step}
    assert {"start_recording", "stop_recording", "show_source", "set_screens", "add_marker", "add_station",
            "remove_station", "run_sync_test", "look_at_screen", "get_state", "schedule_recording",
            "list_schedules", "cancel_schedule"} <= used


@pytest.mark.parametrize("fast_path", [True, False])
def test_reference_answers_pass_every_case(fast_path):
    results, info = run_all(provider=ReferenceProvider(), fast_path=fast_path)
    assert [r.id for r in results if not r.ok] == []
    assert info["passed"] == len(CASES)


def test_fast_path_alone():
    results, info = run_all()
    by_id = {r.id: r for r in results}
    assert by_id["start"].ok and by_id["start"].handled_by == ["fast_path"]
    assert by_id["stop_yes"].handled_by == ["fast_path", "confirmation"]
    assert by_id["schedule_weekdays"].reason == "needs a model"
    assert info["passed"] == info["passed_without_model"] >= 10
    assert info["passed"] + info["needs_model"] == info["cases"]
    assert info["fast_path_ms_median"] < 50


def test_a_wrong_answer_fails_the_case():
    case = next(c for c in CASES if c.id == "start_two_screens")
    wrong = ReferenceProvider([])  # answers without calling any tool
    result = run_case(case, wrong)
    assert not result.ok and "recording should be on" in result.reason


def test_demo_room_follows_the_control_room():
    room = DemoRoom(lab_layout())
    with pytest.raises(RuntimeError, match="Markers need"):
        room.mark("x")
    with pytest.raises(RuntimeError, match="during a recording"):
        room.validate()
    room.start()
    with pytest.raises(RuntimeError, match="already"):
        room.start()
    room.set_monitors("10.0.0.2:5000", [2])
    with pytest.raises(ValueError, match="not being recorded"):
        room.switch("10.0.0.2:5000#1")
    with pytest.raises(ValueError, match="Unknown screen"):
        room.set_monitors("10.0.0.3:5000", [2])
    room.stop()
    assert room.state()["session"]["state"] == "assembling"


def test_ollama_token_rates():
    http = FakeHttp()
    try:
        http.routes[("POST", "/api/chat")] = lambda body: (200, {
            "model": body["model"], "message": {"role": "assistant", "content": "Hi"}, "done": True,
            "done_reason": "stop", "prompt_eval_count": 1200, "prompt_eval_duration": 400_000_000,
            "eval_count": 30, "eval_duration": 1_000_000_000, "load_duration": 0, "total_duration": 1_500_000_000})
        provider = OllamaProvider("qwen3.5:9b", http.url)
        evaluate.warm_up(provider)
        assert provider.stats == []  # the warm-up is left out
        case = next(c for c in CASES if c.id == "schedule_daily")
        info = evaluate.summary([run_case(case, provider)], provider)
        assert info["output_tokens_per_s"] == 30.0 and info["prompt_tokens_per_s"] == 3000.0
        assert info["model_requests"] == 1 and info["provider"]["model"] == "qwen3.5:9b"
    finally:
        http.close()


def test_command_line(capsys):
    assert evaluate.main(["--fast-path-only", "--case", "start", "--case", "schedule_daily", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["summary"]["cases"] == 2 and data["summary"]["needs_model"] == 1
    assert evaluate.main(["--reference", "--case", "stop_no"]) == 0
    assert "Passed: 1 / 1" in capsys.readouterr().out
