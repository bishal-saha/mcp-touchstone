"""DEFECT: prompts/get with an unknown name returns an empty prompt. Expected: MCP-CONF-014."""

from _kit import PROMPTS, discover_result, get_prompt, modern, serve


def get(params: dict) -> dict:
    if params.get("name") == "forecast":
        return get_prompt(params)
    return modern({"messages": []}, cacheable=False)  # the defect: should be error -32602


serve(
    {
        "server/discover": lambda params: discover_result({"prompts": {}}, "unknown-prompt-ok"),
        "prompts/list": lambda params: modern({"prompts": PROMPTS}),
        "prompts/get": get,
    }
)
