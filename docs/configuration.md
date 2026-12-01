# Configuration

Everything can be given on the command line; the same settings can live in `mcp-touchstone.toml`
next to the server's code. **The command line wins over the file**, and the file wins over the
defaults. Use `--config PATH` for another file, `--no-config` to ignore it.

```toml
[run]
command = ["uv", "run", "python", "server.py"]   # or: url = "http://127.0.0.1:8000/mcp"
profile = "auto"            # auto | modern | legacy
timeout = 10                # seconds per reply
fail_on = "high"            # info | low | medium | high | critical
mode = "safe"               # safe | sandbox
allow_tools = []            # extra tools safe mode may call
suites = []                 # empty: all of them
fuzz_budget = 200           # most tool calls the fuzzer and the canaries may make
judge = "off"               # off | mock | claude
judge_model = "claude-opus-5-5"
judge_budget_usd = 0.25
pins = "mcp-touchstone-pins.json"         # tool-definition pins (MCP-SEC-003)
baseline = "mcp-touchstone-baseline.json" # known findings
sandbox_image = "python:3.12-slim"
sandbox_mount = "."         # or "none"
sarif_location = "server.py"
headers = { Authorization = "Bearer ${MCP_TOKEN}" }
reports = { sarif = "out/mcp-touchstone.sarif", junit = "out/junit.xml" }

[[ignore]]
check = "MCP-SEC-004"
match = "tool 'read_file'"
reason = "read_file exists to read any file the user names"
```

Rules:

- Unknown sections and keys are errors: a typo must not silently switch a setting off.
- `headers` values must be `${VAR}` or `Scheme ${VAR}`: no token is ever written into the file.
  A variable that is not set is an error.
- `pins`, `baseline` and `reports` paths are relative to the config file; `sarif_location` is
  relative to the repository root (where code scanning looks); `command` runs in the current folder.
- Every `[[ignore]]` needs a `reason`. `match` is a piece of the finding's message. Accepted
  findings stay in every report, marked with the reason, and never fail the run. An entry that
  matches nothing is pointed out, so it can be removed.
- `--i-own-this-server` and `--with-official` are command-line only: they acknowledge one run, they
  are not a setting.
