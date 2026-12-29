# Web app demo (local)

A real browser (headless Chromium at phone size, fake camera, a
Polly-spoken question as its microphone) called the real Pairline
voice agent through the built app, the call server's token endpoint
and a local LiveKit server. Produced by `scripts/demo_app.py`.

- Result: PASS
- Call screen up 1.5 s after tapping Call my agent
- Answer in the transcript 22.3 s after the tap
- Live activity: 2 tool calls shown on joining; one sent during the call appeared 1.8 s later
- View diff: the real patch from the agent's repo, masked, in the app
- Wrong call key: the app said "That call key is wrong. Enter it again."
- Manifest: Pairline, display standalone, 3 icons
- Page errors: ['No token before the call button is tapped.', 'No token before the call button is tapped.']

## Transcript as shown in the app

```
Pairline
Speaking · 00:22 · claude-code
live
Live activity
Transcript
Hi, this is Pairline. Ask me what your agent is doing.
What is my agent doing right now?
Your agent is building the notes page. It has finished the header and search box and is now working on the list.
Scroll to end
END
CALL
Color scheme toggle
Enable dark color scheme
Enable light color scheme
Enable system color scheme
```

![call key](app-1-call-key.png) ![call button](app-2-call-button.png) ![live activity](app-3-live.png) ![diff](app-4-diff.png) ![transcript](app-5-transcript.png)
