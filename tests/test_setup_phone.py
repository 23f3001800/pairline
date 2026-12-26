import secrets

import pytest

from scripts.setup_phone import ROOM_PREFIX, build_requests


def test_builds_a_capped_authenticated_trunk_and_per_call_rooms():
    # A random throwaway value: no credential is hard-coded in the repo.
    throwaway = secrets.token_urlsafe(12)
    trunk, rule = build_requests("+61200000000", username="chime", password=throwaway)

    assert list(trunk.trunk.numbers) == ["+61200000000"]
    assert trunk.trunk.auth_username == "chime"
    assert trunk.trunk.auth_password == throwaway
    assert trunk.trunk.max_call_duration.seconds == 600
    assert rule.rule.dispatch_rule_individual.room_prefix == ROOM_PREFIX


def test_refuses_an_open_trunk():
    with pytest.raises(ValueError, match="open trunk"):
        build_requests("+61200000000", username="", password="")


def test_ip_allow_list_is_enough_without_a_password():
    trunk, _ = build_requests(
        "+61200000000", username="", password="", allowed_addresses=["203.0.113.0/24"]
    )
    assert list(trunk.trunk.allowed_addresses) == ["203.0.113.0/24"]


@pytest.mark.parametrize(
    "bad", ["0412345678", "61200000000", "+0123", "+61 2 0000 0000"]
)
def test_rejects_non_e164_numbers(bad):
    with pytest.raises(ValueError, match="E.164"):
        build_requests(bad, username="u", password="p")
