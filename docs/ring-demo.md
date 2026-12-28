# Ring demo: your agent calls you (local)

Produced by `scripts/demo_ring.py`. Real daemon, call server, service
worker, app and voice agent; the push service is a stand-in (see the
script's docstring). Rings were 8 s apart here (60 s normally).

- Result: PASS
-  0.3 s  ring 1: claude-code is calling
-  8.3 s  ring 2 (same notification rings again)
- 16.5 s  call_human returned: missed, agent paused = missed; notification now: Missed call from claude-code
- called back: the call agent opened with the reason; agent resumed = True
-  1.4 s  answered while ringing: call_human returned answered after 1 ring(s); retry with the same key: same call = True, repeat = True
- Paused after the missed call (status reply): True
- Push messages sent, in order: ring 1, ring 2, missed 2, ring 1
- Page errors: ['No token before the call button is tapped.', 'No token before the call button is tapped.']

## What the app showed after answering call 2

```
Hi, this is Pairline. Your claude-code agent called you: Tests pass. Approve pushing the release branch to main?
Scroll to end
END
CALL
Color scheme toggle
Enable dark color scheme
Enable light color scheme
Enable system color scheme
```

![missed call](ring-1-missed-call.png) ![called back](ring-2-called-back.png) ![answered](ring-3-answered.png)
