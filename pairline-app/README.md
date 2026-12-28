# Pairline web app

An installable web app (PWA) for calling your coding agent from your phone or
your laptop: a big **Call my agent** button, then a voice call with the
Pairline call agent. You can turn on the camera, share your screen (on desktop
browsers; phone browsers can't share the screen), and read the transcript.

Based on LiveKit's [agent-starter-react](https://github.com/livekit-examples/agent-starter-react)
(MIT, see `LICENSE`), commit `8387d98`. Changes from the starter:

- No Next.js token route. The app is a static site (`output: 'export'`), and
  it gets its token from the Pairline call server (`pairline/call_server.py`).
- A call key, typed in once and kept only on this device (localStorage), is
  sent as `Authorization: Bearer …`. A token is fetched only when you tap
  the call button, never on page load.
- The token sends the `pairline` agent to a new room (explicit dispatch), so
  the agent name is set on the server, not in the browser.
- Pairline welcome screen, error messages and icons, no LiveKit header; web
  app manifest and service worker (`public/sw.js`) so it installs like an app.
- Your agent can ring this device: **Let my agent ring this device** turns on
  Web Push; `public/sw.js` shows the ringing notification and opens
  `/?call=<id>&agent=…&reason=…` when tapped, where **Answer** joins the call
  with the call's id. On iPhone and iPad, push works only from the app added
  to the Home Screen (iOS 16.4 or later).

## Run it locally

From the repo root (see the main README for the daemon and voice worker):

```sh
uv run python -m pairline.call_server key   # prints a call key and its SHA-256
# put PAIRLINE_CALL_KEY_SHA256=<hash> in .env, then:
uv run python -m pairline.call_server serve # http://127.0.0.1:7803

cd pairline-app
../.venv/node-tools/node_modules/.bin/pnpm install
../.venv/node-tools/node_modules/.bin/pnpm dev   # http://localhost:3000
```

`NEXT_PUBLIC_PAIRLINE_API_URL` (see `.env.example`) points the app at the
call server's API; it is baked in at build time. `pnpm build` writes the static site
to `out/`.

A phone can only use the microphone on https (or localhost), so calling from
a phone needs the app on an https address.
