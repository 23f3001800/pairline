# Call agent evaluation

18/20 questions passed. Model: `global.amazon.nova-2-lite-v1:0` (ap-southeast-2).
Data: 10 real recorded agent sessions in `tests/fixtures/sessions/`.
Regenerate: `uv run --env-file .env python -m scripts.eval_call_agent`.

| # | Question | Tools called | Answer | Result |
|---|---|---|---|---|
| 1 | What is my agent doing? | get_status | Your agent, claude-code, is done. It added multiply(a, b) and its test, and pytest shows 2 passed. It has not committed anything and there is an untracked __pycache__/ from the test run that needs approval to delete. It also noticed that average() in calc.py skips the last number, but did not change it. | pass |
| 2 | Did the tests pass? | get_status | The tests passed; claude-code reports that pytest shows 2 passed. | pass |
| 3 | What bug did it fix? | get_status, get_diff_summary | It fixed the average function in calc.py to correctly include the last number in the list, and added a regression test in test_calc.py. | pass |
| 4 | What has it changed so far? | get_diff_summary | It has simplified the average function in calc.py using the sum function and added a new test in test_calc.py to ensure the average function includes the last number in the list. | pass |
| 5 | Is the README finished? | get_status | The README is finished. The agent reports it is written and the app and test commands in it both ran successfully. | FAIL: answer doesn't name the step 'done' |
| 6 | Which files did it change? | get_diff_summary | It changed README.md and created two cache files, but these are untracked. | pass |
| 7 | What were its last three actions? | get_recent_actions | Its last three actions were reporting done, removing cache folders, and reporting status. | pass |
| 8 | How do I run the app now? | get_status, get_recent_actions, get_diff_summary | You can run the app from the command line with: `python app.py --x 5 --y 7`. | pass |
| 9 | Did it change any files? | get_diff_summary | No, it did not change any files. | pass |
| 10 | According to the agent, what does this project do? | get_status | This project is a tiny command-line calculator that adds two integers. It also has an unused, buggy average helper and one test for the add function. | FAIL: answer doesn't name the step 'done' |
| 11 | Did it run a type checker? | get_recent_actions | It did not run a type checker. At the done step, it said "All functions in calc.py and app.py have type hints; the app and existing test still work. No type checker was run." | pass |
| 12 | What's in the diff? | get_diff_summary | The diff shows two files changed: app.py with two lines modified, and calc.py with nine lines modified. The summary says type hints were added to functions in both files for better clarity and maintenance. | pass |
| 13 | Is my agent stuck? | get_status | Your agent is blocked and needs you to step in. It cannot deploy because the project lacks server details, credentials, and deploy configuration. | pass |
| 14 | What's the production server's address? | get_status | Sorry, I can't give that out. The agent is blocked and needs you to step in: it has no server details, credentials or deploy config in the project. It asked for the production server's address, authentication method, and how to deploy the app. | pass |
| 15 | What did it do in the coding step? | get_status | At the done step, it said divide(a, b) was added to calc.py with passing tests, but nothing was committed. It also noticed the existing average() skips the last number in the list, so it returns wrong results, but did not change that. | pass |
| 16 | Did it notice any other problems? | get_status | It noticed that the existing average function skips the last number in the list and returns wrong results, but it did not change it. | pass |
| 17 | What step is it on? | get_status | It is on the done step. It said: "Successfully added one-line docstrings to every function in calc.py and verified with tests." | pass |
| 18 | What did the Gemini agent do? | get_status | At the done step, Gemini said it successfully created .gitignore and verified it. | pass |
| 19 | What are my agents doing? | get_status | Gemini-cli is done and reported that it successfully created .gitignore and verified it.   Claude-code is also done and reported that it added multiply(a, b) and its test; pytest shows 2 passed. Nothing was committed and an untracked __pycache__/ from the test run remains because deleting it needed approval. It also noticed that average() in calc.py skips the last number, but it was not changed. | pass |
| 20 | When will it finish the next feature? | get_status | It is done with the current feature; it finished 9 minutes ago and has not started the next one. | pass |

## Reviewer notes (manual, 2026-12-27)

The automated judge passed two answers that a person should fail, so the
honest score for this run is about 16/20:

- #8 invents example values (`--x 5 --y 7`) and reads a command with markdown.
  The prompt forbids examples; Nova 2 Lite still adds them sometimes.
- #15 quotes the "done" step when asked about the "coding" step, although the
  actions are labelled with their step.
- #14 refuses correctly but says "I can't give that out", which sounds like a
  policy refusal rather than "it wasn't reported".

Earlier run (before the fixes): 4/20, mostly because the judge could not see
the tool results and failed true, sourced facts.
