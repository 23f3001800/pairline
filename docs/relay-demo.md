# Relay demo (local)

Real processes on 127.0.0.1: relay (:7832), daemon (:7831) linked out
to it, and the call agent (Nova 2 Lite, text mode) that has only the
relay URL and a client token. Produced by `scripts/demo_relay.py`.

## Relay up, daemon linked

- Asked: What is my agent doing?
- Tools: get_status
- Tool result: claude-code (session demo-1): step 'testing' (reported just now). Its words: "Moved db.py to Postgres; running the test suite now, 14 of 20 done."
- Reply (5.9 s): Your agent is in the testing step, running the test suite after moving db.py to Postgres. It has completed 14 out of 20 tests so far.

## Relay killed

- Asked: Is it done yet?
- Tools: get_status
- Tool result: Couldn't reach the Pairline relay, so there is no data. The laptop may be fine; the relay is down or unreachable.
- Reply (4.2 s): Sorry, I can't tell you the status because the Pairline relay is down or unreachable. Check your network or try again later.

## Relay restarted; link back 7.6 s after the kill

- Asked: And now?
- Tools: get_status, get_recent_actions, get_diff_summary
- Tool result: claude-code (session demo-1): step 'testing' (reported just now). Its words: "Moved db.py to Postgres; running the test suite now, 14 of 20 done." / Last 1 action(s) of claude-code (session demo-1), oldest first:
- just now, during step 'testing', status report: [testing] Moved db.py to Postgres; ru
- Reply (8.2 s): The agent is still testing. It has moved db.py to Postgres and is running the test suite, with 14 of 20 tests done so far.

## Daemon link log

```
pairline.relay_link relay link up (ws://127.0.0.1:7832/daemon, connection 1)
pairline.relay_link relay link down: received 1012 (service restart); then sent 1012 (service restart)
pairline.relay_link reconnecting to the relay in 1.4 s
pairline.relay_link relay link down: [Errno 111] Connect call failed ('127.0.0.1', 7832)
pairline.relay_link reconnecting to the relay in 1.2 s
pairline.relay_link relay link down: [Errno 111] Connect call failed ('127.0.0.1', 7832)
pairline.relay_link reconnecting to the relay in 5.1 s
pairline.relay_link relay link up (ws://127.0.0.1:7832/daemon, connection 2)
```
