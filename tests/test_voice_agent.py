"""The yes that releases an instruction is the user's own words."""

from types import SimpleNamespace

from pairline.voice_agent import last_user_words


def context(*items):
    history = SimpleNamespace(
        items=[SimpleNamespace(role=r, text_content=t) for r, t in items]
    )
    return SimpleNamespace(session=SimpleNamespace(history=history))


def test_takes_the_last_thing_the_user_said():
    ctx = context(
        ("user", "Tell it to use Postgres"),
        ("assistant", "I'll tell it: Use Postgres. OK?"),
        ("user", " Yes "),
        ("assistant", "Delivering"),
    )
    assert last_user_words(ctx) == "Yes"


def test_nothing_said_yet():
    assert last_user_words(context(("assistant", "Hi"))) == ""
