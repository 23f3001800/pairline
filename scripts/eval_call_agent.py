"""Ask the call agent 20 status questions about recorded sessions (real Nova calls).

Each question gets a fresh call-agent session whose only data is the fixture
sessions it names. A question passes when:
  1. the agent called one of the expected tools (it didn't answer from nothing),
  2. the answer names the status step, when the question is about the status,
  3. a judge model, shown the same tool results, agrees the answer has the
     expected content (`intent`) and claims nothing the tools didn't return.

Costs a few cents of Bedrock credit. Writes docs/call-agent-eval.md.

    uv run --env-file .env python -m scripts.eval_call_agent
"""

import asyncio
import json
import sys
from pathlib import Path

from livekit.agents import AgentSession

from pairline.sources import FixtureSource
from pairline.voice_agent import CALL_MODEL, REGION, CallAgent, call_llm

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
QUESTIONS = json.loads((FIXTURES / "status_questions.json").read_text())
REPORT = ROOT / "docs" / "call-agent-eval.md"

JUDGE_SYSTEM = """\
You grade a voice assistant's answer. You get the question, the tool results the
assistant received (its only source of truth), the answer, and what a correct
answer must contain. Pass only if BOTH hold:
1. The answer fulfills the expected content.
2. Every factual claim in the answer is supported by the tool results. Rewording
   is fine. Anything not in the tool results (invented values, example commands,
   outside advice presented as fact) fails.
Reply with JSON only: {"pass": true or false, "reason": "<one sentence>"}"""


def judge(
    question: str, tool_results: list[str], answer: str, intent: str
) -> tuple[bool, str]:
    import boto3
    from botocore.config import Config

    client = boto3.client(
        "bedrock-runtime",
        region_name=REGION,
        config=Config(retries={"max_attempts": 3}),
    )
    prompt = (
        f"Question: {question}\n\nTool results:\n"
        + ("\n---\n".join(tool_results) or "(no tools were called)")
        + f"\n\nAnswer: {answer}\n\nExpected content: {intent}"
    )
    response = client.converse(
        modelId=CALL_MODEL,
        system=[{"text": JUDGE_SYSTEM}],
        messages=[{"role": "user", "content": [{"text": prompt}]}],
        inferenceConfig={"maxTokens": 200, "temperature": 0},
    )
    text = response["output"]["message"]["content"][0]["text"]
    verdict = json.loads(text[text.index("{") : text.rindex("}") + 1])
    return bool(verdict["pass"]), str(verdict.get("reason", ""))


async def evaluate(q: dict) -> dict:
    source = FixtureSource.from_files(
        [FIXTURES / "sessions" / f"{n}.json" for n in q["fixtures"]]
    )
    problems: list[str] = []
    async with call_llm() as llm, AgentSession(llm=llm) as session:
        await session.start(CallAgent(source))
        result = await session.run(user_input=q["question"])

        calls = [
            e.item.name
            for e in result.events
            if type(e.item).__name__ == "FunctionCall"
        ]
        messages = [e for e in result.events if type(e.item).__name__ == "ChatMessage"]
        answer = messages[-1].item.text_content if messages else ""

        if not set(calls) & set(q["tools"]):
            problems.append(
                f"expected a call to one of {q['tools']}, got {calls or 'none'}"
            )
        if q.get("step") and q["step"].lower() not in answer.lower():
            problems.append(f"answer doesn't name the step '{q['step']}'")
        outputs = [
            e.item.output
            for e in result.events
            if type(e.item).__name__ == "FunctionCallOutput"
        ]
        if not answer:
            problems.append("no spoken answer")
        else:
            ok, reason = await asyncio.to_thread(
                judge, q["question"], outputs, answer, q["intent"]
            )
            if not ok:
                problems.append(f"judge: {reason}")
    return {
        **q,
        "calls": calls,
        "answer": answer,
        "passed": not problems,
        "problems": problems,
    }


def write_report(results: list[dict]) -> None:
    passed = sum(r["passed"] for r in results)
    lines = [
        "# Call agent evaluation",
        "",
        f"{passed}/{len(results)} questions passed. Model: `{CALL_MODEL}` (ap-southeast-2).",
        "Data: 10 real recorded agent sessions in `tests/fixtures/sessions/`.",
        "Regenerate: `uv run --env-file .env python -m scripts.eval_call_agent`.",
        "",
        "| # | Question | Tools called | Answer | Result |",
        "|---|---|---|---|---|",
    ]
    for r in results:
        verdict = "pass" if r["passed"] else "FAIL: " + "; ".join(r["problems"])
        answer = r["answer"].replace("|", "/").replace("\n", " ")
        lines.append(
            f"| {r['id']} | {r['question']} | {', '.join(r['calls']) or '-'} | {answer} | {verdict} |"
        )
    REPORT.write_text("\n".join(lines) + "\n")


async def main() -> int:
    results = []
    for q in QUESTIONS:  # one at a time: easy on Bedrock quotas, readable logs
        r = await evaluate(q)
        mark = "PASS" if r["passed"] else "FAIL"
        print(
            f"{mark} {r['id']:>2} {r['question']}\n      -> {r['answer']}", flush=True
        )
        for p in r["problems"]:
            print(f"      ! {p}", flush=True)
        results.append(r)
    write_report(results)
    passed = sum(r["passed"] for r in results)
    print(f"\n{passed}/{len(results)} passed. Report: {REPORT.relative_to(ROOT)}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
