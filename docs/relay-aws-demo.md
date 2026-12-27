# Relay demo on AWS (ap-southeast-2)

The daemon runs on the laptop and links out to API Gateway (WebSocket);
the call agent (Nova 2 Lite, text mode) reaches it only through the HTTP
API, via Lambda and DynamoDB. Produced by `scripts/demo_relay_aws.py`.

- Daemon linked to the WebSocket API in 4.4 s.

## 1. Question through the AWS relay

- Asked: What is my agent doing?
- Tools: get_status
- Tool result: claude-code (session demo-aws): step 'coding' (reported just now). Its words: "Building the notes page; header and search box done, list next."
- Reply (7.1 s): Your agent is building the notes page. It has finished the header and search box and is now working on the list.

- 2. A 662 KB camera JPEG went up with the instruction in about 38 parts, in 7.8 s; the daemon saved 662 KB (identical size). Read-back: "I'll tell it: Make the list look like this, with the picture from your camera. OK?"

- 3. AWS dropped the daemon's connection (DeleteConnection); the link was back 3.6 s later.

## 4. Question after the reconnect

- Asked: Is it still coding?
- Tools: get_status
- Tool result: claude-code (session demo-aws): step 'coding' (reported just now). Its words: "Building the notes page; header and search box done, list next."
- Reply (7.2 s): Yes, it is still coding. It is building the notes page; the header and search box are done, and it is now working on the list.

## Daemon link log

```
pairline.relay_link relay link up (wss://<ws-api>/live, connection 1)
pairline.relay_link reconnecting to the relay in 1.0 s
pairline.relay_link relay link up (wss://<ws-api>/live, connection 2)
```
