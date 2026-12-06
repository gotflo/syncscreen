# Changelog

## 0.1.0 (unreleased)

First public version.

- Several screens per PC and several PCs: any screen can be included or
  excluded before or during a recording; a PC can leave a recording and join
  it again.
- Native resolution up to 4K (or 1080p for lighter PCs), hardware encoding
  when available (NVENC, Quick Sync, AMF), final video from Full HD to 4K.
- Image quality checked by measurement: right colors in every player (BT.709
  with its tags), constant quality 17 on NVENC with the conversion done by the
  GPU, 1080p screens doubled pixel for pixel in a 4K video, screens that fit
  are never resampled, half-second file fragments (about 1 s lost after a
  crash), and the CPU encoder limited to 1080p so it keeps every image.
- Mouse pointer in the recordings (Windows). Neither capture method puts it in
  the image, so it is drawn with its real shape, at its place, only on the
  screen that holds it. A setting hides it; it is shown by default. At 4K it
  costs 0.06 ms per new screen image; when only the pointer moves on a still
  screen, one copy of the image, never more than one copy per image.
- Low disk warning based on how fast the disk fills during a recording.
- Max quality: the color of every pixel is kept (4:4:4) from the recording to
  the final video, with NVENC or x264. Colored text and instruments stay sharp
  (color error on colored text 2.9 down to 0.3, measured), for 6 to 22% more
  data. These videos play in VLC or mpv, not in the Windows player.
- Sound: each PC can record the sound of its screen and its microphone, chosen
  in its card. Lossless FLAC files timed by the PC's clock (no encoder delay at
  the start), lost sound filled with silence, clock drift fitted at the
  assembly by doubling or removing single samples. The final video mixes them
  on the images' timeline: test beeps land within 0.1 ms. A missing device does
  not stop the recording: the page says which sound was not recorded.
- Same application on every PC; any PC can drive a recording, or one PC can
  be designated host and manage everything for the others.
- Clock offset and drift measured during the session and corrected per
  recording; synchronization test with screen flashes measured in the videos.
- Live switching with real-time state on every page, live program output,
  markers, automatic director (suggest or automatic).
- Non-destructive editing: every full recording is kept; `syncscreen compose`
  rebuilds the video with other switches; exports to EDL, OpenTimelineIO and
  FCPXML; synchronization report in JSON and HTML.
- Lab Streaming Layer output: frame timestamps of every recording and event
  markers.
- Security: signed requests between PCs, private networks only, strict page
  policy.
- Robust to failures: a PC lost during a recording is detected, another
  screen goes on air, and the PC joins again on its own when it answers; an
  interrupted session (control room stopped) can be assembled from its
  journal; a released host cannot take PCs back on its own.
- The final video ends at the Stop press, never reads a recording outside its
  own time, and every piece is checked frame by frame.
- Assistant: drives the recording from plain English or French, by text or
  voice. A local model through Ollama by default, simple commands without any
  model, confirmation before stopping, MCP server (`syncscreen mcp`) and
  LangChain tools; an online model only when chosen on purpose.
- Local model installed on demand from the Assistant panel (Ollama, then the
  model suited to the graphics card); no model ships with the package.
- Errors and notices come with codes, translated by the page (English and
  French).
- Network search warns when another PC has a different key.
- Station protocol version 2.
