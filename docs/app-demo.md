# Web app demo (local)

A real browser (headless Chromium at phone size, fake camera, a
Polly-spoken question as its microphone) called the real Pairline
voice agent through the built app, the call server's token endpoint
and a local LiveKit server. Produced by `scripts/demo_app.py`.

- Result: PASS
- Call screen up 1.5 s after tapping Call my agent
- Answer in the transcript 21.8 s after the tap
- Wrong call key: the app said "That call key is wrong. Enter it again."
- Manifest: Pairline, display standalone, 3 icons
- Page errors: ['No call yet.', 'No call yet.']

## Transcript as shown in the app

```
Hi, this is Pairline. Ask me what your agent is doing.
What is my agent doing right now?
Claude is building the notes page. It has done the header and search box, and is now on the list.
Scroll to end
END
CALL
Color scheme toggle
Enable dark color scheme
Enable light color scheme
Enable system color scheme
```

![call key](app-1-call-key.png) ![call button](app-2-call-button.png) ![in call](app-3-in-call.png)
