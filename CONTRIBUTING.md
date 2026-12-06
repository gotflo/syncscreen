# Contributing to SyncScreen

Thank you for helping. Issues and pull requests are welcome in English or
French.

## Set up

```
python -m venv .venv
.venv\Scripts\activate            (Windows)  or  source .venv/bin/activate
pip install -e ".[dev,ffmpeg]"
```

Run a station with synthetic screens (no real capture, two screens):

```
syncscreen serve --synthetic --port 5300 --data-dir ./tmp/a --name PC-A
```

Start a second one on port 5301 with another data folder, copy `key.txt` from
the first data folder into the second, then add `<your IP>:5301` from the page
of the first one.

## Before a pull request

```
ruff check src tests
python -m pytest -q
bandit -q -r src -c pyproject.toml
```

- Code, comments and identifiers are in English. User-facing texts exist in
  English and French (`static/app.js`, `I18N`).
- Keep the station protocol compatible, or raise `PROTOCOL_VERSION` in
  `src/syncscreen/__init__.py`: every PC must run the same version.
- New behavior comes with tests. Tests never use the network outside
  loopback, never call a paid API and never need a real screen.
- Describe in the pull request what you measured (timings, synchronization
  error, quality metrics) when a change touches capture, encoding or clocks.
