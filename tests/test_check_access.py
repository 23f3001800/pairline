from unittest.mock import Mock

from botocore.exceptions import ClientError

from scripts.check_access import MODELS, check_access


def test_check_access_invokes_each_model_and_prints_success(capsys):
    client = Mock()

    assert check_access(client) is True

    assert [item.kwargs["modelId"] for item in client.converse.call_args_list] == [
        model_id for _, model_id in MODELS
    ]
    assert capsys.readouterr().out.splitlines() == [f"{name}: OK" for name, _ in MODELS]


def test_check_access_reports_a_failed_model_and_keeps_going(capsys):
    throttled = ClientError(
        {
            "Error": {
                "Code": "ThrottlingException",
                "Message": "Too many tokens per day",
            }
        },
        "Converse",
    )
    client = Mock()
    client.converse.side_effect = [throttled, {}]

    assert check_access(client) is False

    first, second = capsys.readouterr().out.splitlines()
    assert (
        first
        == f"{MODELS[0][0]}: FAILED (ThrottlingException: Too many tokens per day)"
    )
    assert second == f"{MODELS[1][0]}: OK"
