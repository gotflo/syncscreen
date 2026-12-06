# Scheduling recordings

SyncScreen can start and stop a recording on its own, at planned times. An entry runs once, every day, or on chosen weekdays.

The PC where the entry is created drives the recording. It starts every station, stops them at the planned end, then assembles the video, exactly as with the record button.

The application must stay open on that PC. It checks the schedule every second.

## Entry format

An entry is a JSON object.

| Key | Required | Meaning |
|---|---|---|
| `name` | no | Displayed name. Default: the start date and time. 80 characters at most. |
| `start` | yes | Local start date and time, for example `2026-12-07T09:00`. Seconds are optional. No time zone. |
| `end` | `end` or `duration` | End date and time. |
| `duration` | `end` or `duration` | Length in seconds, from 10 s to 24 h (86400 s). |
| `repeat` | no | `{"every": "day"}`: every day. `{"every": "week", "days": [0, 2]}`: chosen weekdays, 0 is Monday, 6 is Sunday. Without `days`, the weekday of `start` is used. |
| `screens` | no | Monitors to record on each station, applied just before the start. Example: `{"local": [1], "a1b2c3": [2]}`. |
| `shown` | no | Id of the station shown at the start of the final video. |
| `enabled` | no | `true` by default. With `false`, the entry is kept but does not run. |

Give `end` or `duration`, never both.

Stations are named by their id. `local` is the PC that drives the recording. Other ids are those of the control room's station list.

For a repeating entry, `start` gives the first possible date and the time of every recording. The length is the same each time.

The scheduler returns each entry with these extra fields: `id`, `end` and `duration` (both always present), `next_start` and `next_end` (next occurrence), `last_run` (last occurrence handled) and `running` (true while recording).

## Examples

Once, 30 minutes:

```json
{"name": "Pilot trial 3", "start": "2026-12-07T09:00", "duration": 1800}
```

Once, with an end time, the local PC shown first:

```json
{"start": "2026-12-07T14:00", "end": "2026-12-07T15:30", "shown": "local"}
```

Monday to Friday, 8:30 to 9:00:

```json
{"name": "Briefing", "start": "2026-12-07T08:30", "duration": 1800,
 "repeat": {"every": "week", "days": [0, 1, 2, 3, 4]}}
```

Every day at 13:00 for one hour, with chosen monitors:

```json
{"start": "2026-12-08T13:00", "duration": 3600, "repeat": {"every": "day"},
 "screens": {"local": [1], "a1b2c3": [2]}}
```

## What is refused

An entry is refused, with a message that says why, when it has:

- an unknown key;
- a badly written date;
- an end before the start;
- a length under 10 s or over 24 h;
- a one-time start more than 60 s in the past;
- an overlap with another enabled entry, or with the scheduled recording running now;
- more than 200 entries in the schedule.

Only one recording runs at a time. A recording may end at the time the next one starts.

## At the start

The scheduler applies the chosen monitors, then starts the recording.

A start may be up to 60 s late.

If a session is already recording, the occurrence is skipped and noted `skipped` in the history.

If the previous session is being finished (files fetched, video assembled), the scheduler waits and starts as soon as it is done. The planned end does not move, so the recording is shorter. With 5 s or less left, the occurrence is skipped.

Tip: leave a few minutes between two scheduled recordings.

## Unreachable stations

If some stations do not answer at the start, the scheduler tries once more without them. The recording happens on the reachable stations, and the history names the missing ones.

If the driving PC itself cannot record, or the second try fails, the occurrence is noted `failed` and the error is shown.

## At the end

The scheduler only stops the session it started.

If someone stopped it by hand before the end, the scheduler does nothing more and notes `stopped_early`. A session started by hand is never stopped by the schedule.

A one-time entry leaves the list after it ran. It stays in the history, which keeps the last 50 runs.

## Editing and removing

Every field can be changed. A `null` value removes `repeat`, `screens` or `shown`.

During a scheduled recording:

- changing `end` or `duration` moves the end of the current recording;
- the start of a running one-time entry can no longer change;
- removing or disabling the entry does not cut the recording. It goes on until its planned end. To stop at once, use the stop button.

## Missed starts, PC off or asleep

If the start passed more than 60 s ago and the recording did not begin, it is not caught up. This happens when the PC was off or asleep, or the application was closed.

The occurrence is noted `missed` in the history, with the number of missed starts. A repeating entry resumes at its next date.

If the application closes during a scheduled recording, the run is noted `interrupted` at the next launch.

Tip: keep the driving PC from going to sleep.

## Daylight saving time

Times follow the PC clock. A 9:00 recording stays at 9:00 after the clock change.

In spring, the clock skips one hour, for example from 2:00 to 3:00. A start inside the skipped hour does not exist that day: it is noted `missed`. A recording running across the jump lasts one hour less.

In autumn, one hour happens twice. Each start still happens only once. A recording running across the change lasts one hour more.

Tip: schedule nothing in that hour on the night of the change.

## History

Each run is noted with a status:

| Status | Meaning |
|---|---|
| `done` | Recorded until the planned end. |
| `stopped_early` | Stopped before the end, by hand or after an error. |
| `skipped` | Not started: a session was already recording, the control room stayed busy, or the entry was disabled. |
| `missed` | Start missed by more than 60 s. |
| `failed` | Starting or stopping failed. |
| `interrupted` | The application closed during the recording. |

## File

Entries, the history and the run in progress are kept in a JSON file, `schedule.json`, in the SyncScreen data folder. They survive a restart.

If the file cannot be read, it is renamed `schedule.json.bad`, the schedule starts empty and the error is shown.

## For developers

The module is `syncscreen.schedule`. It only uses the standard library.

```python
from syncscreen.schedule import Scheduler

scheduler = Scheduler(room, data_dir / "schedule.json")
scheduler.start()
entry = scheduler.add({"start": "2026-12-07T09:00", "duration": 1800})
scheduler.update(entry["id"], {"duration": 3600})
scheduler.list()          # entries, the next one first
scheduler.next_runs(5)    # next occurrences, repeats expanded
scheduler.state()         # everything the interface shows
scheduler.remove(entry["id"])
scheduler.close()
```

An invalid entry raises `ValueError`. An unknown id raises `UnknownEntry`, which is also a `ValueError`.
