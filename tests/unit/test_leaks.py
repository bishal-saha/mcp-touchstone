"""p4-s03: stack-trace detection in anything a server sends back."""

import pytest

from mcp_touchstone.leaks import stack_trace_in, strings_in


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
