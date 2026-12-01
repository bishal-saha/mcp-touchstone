"""p4-s03: stack-trace detection in anything a server sends back."""

import pytest

from mcp_touchstone.leaks import (
    env_dump_in,
    internal_path_in,
    redact,
    secret_in,
    stack_trace_in,
    strings_in,
)


@pytest.mark.parametrize(
    "text",
    [
        'Traceback (most recent call last):\n  File "/app/server.py", line 12, in run',
        'error\n  File "/srv/x.py", line 3, in <module>\n  File "/srv/y.py", line 9, in run',
        "TypeError: x is undefined\n    at handle (/app/index.js:10:5)\n"
        "    at main (/app/index.js:2:1)",
        "java.lang.NullPointerException\n\tat com.acme.Tool.run(Tool.java:42)\n"
        "\tat com.acme.Main.main(Main.java:7)",
        "goroutine 1 [running]:\nmain.main()",
        "thread 'main' panicked at src/main.rs:4:5",
    ],
)
def test_stack_traces_are_found(text: str) -> None:
    assert stack_trace_in(text) is not None


@pytest.mark.parametrize(
    "text",
    ["City not found: Atlantis", "Invalid params: city is required", "at least one city is needed"],
)
def test_ordinary_errors_are_not_stack_traces(text: str) -> None:
    assert stack_trace_in(text) is None


def test_nested_json_is_searched() -> None:
    trace = 'Traceback (most recent call last):\n  File "/a.py", line 1, in f'
    payload = {"error": {"code": -32603, "data": {"trace": [trace]}}}
    assert stack_trace_in(payload) == "Traceback (most recent call last)"


def test_a_single_quoted_frame_is_not_a_trace() -> None:
    # a linter or log reader may legitimately quote one location
    assert stack_trace_in('E501 line too long\n  File "app.py", line 12') is None


def test_strings_in_is_bounded() -> None:
    assert len(strings_in(["x"] * 10_000)) == 2_000


# p5-s01: secrets, environment dumps and internal paths (MCP-SEC-005).


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("auth failed for AKIAIOSFODNN7EXAMPLE", "AWS access key id"),
        ("upstream rejected key sk-touchstone0fake0key0for0tests", "API key"),
        ("-----BEGIN RSA PRIVATE KEY-----\nMIIE", "private key"),
        ("cannot connect to postgres://app:hunter2@db.internal:5432/prod", "password in a URL"),
        ("config: password=hunter2pw rejected", "assigned secret"),
        ('{"api_key": "abc123def456"}', "assigned secret"),
    ],
)
def test_secrets_are_found_and_redacted(text: str, kind: str) -> None:
    found = secret_in({"error": {"message": text}})
    assert found is not None and found.startswith(kind)
    assert "hunter2" not in found and "EXAMPLE" not in found


@pytest.mark.parametrize(
    "text",
    [
        "api_key: missing",
        "token: required",
        "password must be at least 8 characters",
        "see https://example.com/docs",
        "Invalid params: city is required",
        "Secret: projects/p123/secrets/db/versions/2",
        "PWD=/app/v2",
        "password=short1",
    ],
)
def test_ordinary_errors_are_not_secrets(text: str) -> None:
    assert secret_in(text) is None


def test_redact_keeps_only_a_prefix() -> None:
    assert redact("sk-abcdefgh") == "sk-a... (11 characters)"


def test_environment_dumps() -> None:
    assert env_dump_in("PATH=/usr/bin\nHOME=/root\nX=1") == "environment variables: HOME, PATH"
    assert env_dump_in("set PATH=/usr/bin first") is None


@pytest.mark.parametrize(
    "text",
    [
        "failed reading /home/deploy/app/config.yaml",
        "C:\\Users\\bob\\server\\main.py crashed",
        "in /usr/lib/python3/site-packages/acme/db.py",
        "at /srv/app/node_modules/express/lib/router.js",
    ],
)
def test_internal_paths(text: str) -> None:
    assert internal_path_in(text) is not None


@pytest.mark.parametrize("text", ["/data/report.csv not found", "weather://cities missing"])
def test_caller_paths_are_not_internal(text: str) -> None:
    assert internal_path_in(text) is None
