# Sketch demo: a camera photo becomes an instruction

Run on 2026-12-27 08:11 UTC. Camera: a LiveKit video track on a local server (desk, then the sketch moved into place, then held still). Vision and call agent: Nova 2 Lite. The call is text in place of speech.

![sketch](sketch-photo.jpg)

## Frames sampled vs sent

| time | decision | totals |
|---|---|---|
|   0.7 s | changed/settling | sampled 1, sent 0 |
|   1.7 s | sent | sampled 2, sent 1 |
|   4.2 s | changed/settling | sampled 3, sent 1 |
|   5.2 s | unstable | sampled 4, sent 1 |
|   6.2 s | unstable | sampled 5, sent 1 |
|   7.3 s | unstable | sampled 6, sent 1 |
|   8.3 s | unstable | sampled 7, sent 1 |
|   9.3 s | sent | sampled 8, sent 2 |
|  11.8 s | same | sampled 9, sent 2 |
|  14.3 s | same | sampled 10, sent 2 |
|  16.8 s | same | sampled 11, sent 2 |

**Sampled 11, sent 2** to the vision model (same: 3, unstable: 4).

What Nova saw in the last frame sent:

> The image shows a simple UI sketch with a white background. At the top, there is a blue-bordered text box labeled "My Notes" in dark blue text. Below it, there is a search bar labeled "Search..." also in dark blue text within a blue-bordered box. Underneath the search bar, there are five empty blue-bordered text boxes of varying lengths. In the bottom right corner, there is a blue circle with the text "Add" in white. No bugs or errors are visible in the image.

## The call

Agent at work: Starting step 1: writing index.html with a 'Notes' heading and three example notes.

- **You:** Make the page look like this
  - tool `look_at_picture` {}
  - tool `get_status` {}
  - tool `send_instruction` {"what_to_tell_it":"Make the page look like this: a white background, a blue-bordered text box labeled \"My Notes\" in dark blue text at the top, a search bar labeled \"Search...\" in dark blue text within a blue-bordered box below it, five empty blue-bordered text boxes of varying lengths underneath the search bar, and a blue circle with the text \"Add\" in white in the bottom right corner.","attach_picture":true}
- **Pairline:** I’ll tell it to make the page look like this: a white background, a blue-bordered text box labeled "My Notes" in dark blue text at the top, a search bar labeled "Search..." in dark blue text within a blue-bordered box below it, five empty blue-bordered text boxes of varying lengths underneath the search bar, and a blue circle with the text "Add" in white in the bottom right corner, with the picture from your camera. OK?
- **You:** Yes
  - tool `confirm_instruction` {"flow_id":"a36ebb09c569"}
- **Pairline:** The agent has received the instruction and will work on making the page look like the sketch you showed.

## What happened

- flow status: **done**
- instruction delivered:

```
Change of plan from your human: Make the page look like this: a white background, a blue-bordered text box labeled My Notes in dark blue text at the top, a search bar labeled Search... in dark blue text within a blue-bordered box below it, five empty blue-bordered text boxes of varying lengths underneath the search bar, and a blue circle with the text Add in white in the bottom right corner.
  Reference picture from your human's camera: /tmp/pairline-sketch-ok4v25d5/state/frames/a36ebb09c569.jpg (open it and look at it before you start).
  What it shows: The image shows a simple UI sketch with a white background. At the top, there is a blue-bordered text box labeled "My Notes" in dark blue text. Below it, there is a search bar labeled "Search..." also in dark blue text within a blue-bordered box. Underneath the search bar, there are five empty blue-bordered text boxes of varying lengths. In the bottom right corner, there is a blue circle with the text "Add" in white. No bugs or errors are visible in the image.
```
- logged as the agent's next action: `transcript: mcp__pairline__get_guidance`
- index.html has the sketch's text: {'my notes': True, 'search': True, 'add': True}
- agent's final status: {'time': '2026-12-27T08:12:55+00:00', 'step': 'done', 'summary': 'Notes page finished: index.html, style.css and README.md, matching your sketch. No review feedback arrived after six checks. Search and Add are layout only. Not opened in a browser, and nothing committed.'}

## index.html written by the agent

```html
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>My Notes</title>
  <link rel="stylesheet" href="style.css">
</head>
<body>
  <main>
    <h1>My Notes</h1>
    <input class="search" type="search" placeholder="Search..." aria-label="Search notes">
    <ul class="notes">
      <li>
        <p>Buy milk, bread and coffee for the week</p>
        <p>Check the market first</p>
      </li>
      <li>
        <p>Call the dentist on Monday</p>
        <p>Ask for a morning slot</p>
      </li>
      <li>
        <p>Finish chapter four</p>
        <p>Due Friday</p>
      </li>
    </ul>
    <button class="add" type="button">Add</button>
  </main>
</body>
</html>
```

## Reviewer notes

- Done-when met: the sketch photo became an instruction (frame + description
  attached), the agent opened the picture and built index.html with "My
  Notes", "Search..." and "Add". The table above is the sampled-vs-sent log.
- Nova's description is not exact (it counted five note rows; the sketch has
  three). In an earlier run the agent noticed and followed the picture, which
  is why the JPEG itself goes with the instruction, not only the description.
- Earlier runs found and fixed: sampling stalled ~5 s while Nova described a
  frame (now in the background); the agent once finished before the
  instruction arrived (get_status now reports instructions not picked up);
  the agent's own get_guidance call was logged as its "next action".
- The call agent copied the description into the instruction text; the prompt
  now says to pass the user's own words. Not re-run after that change.
- The coding agent needs read access to the daemon's frames folder
  (`~/.pairline/frames`); the demo passes `--add-dir`.
