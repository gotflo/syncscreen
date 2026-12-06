# Security

SyncScreen is meant for a trusted local network (a lab, a classroom, a
simulator room). Its security model:

- The web page of a station only answers this PC (loopback), private
  addresses and VPN addresses (100.64.0.0/10). Public addresses are refused.
- Every request from another station is signed with a shared key (HMAC-SHA256
  over the time, a random nonce, the method, the path and the body). The key
  itself never travels on the network. Replayed or late requests are refused.
- Before trusting a station, a control room checks that it can prove it holds
  the same key.
- The Host header must be `localhost`, the computer name or an IP address,
  which blocks DNS rebinding from a web page.
- Requests that change something must be JSON: a browser cannot send them from
  another site without a preflight, which SyncScreen never approves.
- Deleting a recording or opening a folder is only allowed from the PC itself.
- A station managed by a host only takes recording orders from that host.
- Pages use a strict Content Security Policy (no inline script, no framing).

Programs running on the same PC as a station are trusted: they can drive it
without the key, like the person sitting at that PC.

The AI assistant runs on a local model by default (Ollama on this PC, or an
OpenAI-compatible server on your network): nothing leaves your network. An
online provider is only used when chosen on purpose
(`SYNCSCREEN_AI_PROVIDER=anthropic`); it then receives your messages, the
session state and, when the assistant looks at a screen, a screen image. The
assistant, its tools and voice commands only answer requests from this PC.

The network search answers carry a short fingerprint of the key (a truncated
HMAC), so a PC with another key is spotted before it is added. It cannot be
turned back into the key.

## Reporting a vulnerability

Please open a private security advisory at
<https://github.com/gotflo/syncscreen/security/advisories/new>. Do not open a
public issue for a vulnerability. Describe the version, the steps to
reproduce and the impact.
