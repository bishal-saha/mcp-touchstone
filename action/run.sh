#!/usr/bin/env bash
# Run mcp-touchstone for the GitHub Action. Every input arrives as an environment variable (never
# interpolated into this script), the server command and extra arguments are split like a shell
# would split them (Python's shlex, no eval), and the script always exits 0: the exit code goes
# to $GITHUB_OUTPUT so the SARIF can be uploaded before the job fails.
set -uo pipefail

split() {  # print the words of $1, NUL-separated
  python3 -c 'import shlex, sys; sys.stdout.write("\0".join(shlex.split(sys.argv[1])))' "$1"
}

if [[ -n "${INPUT_COMMAND:-}" && -n "${INPUT_URL:-}" ]]; then
  echo "::error::Give either 'command' or 'url', not both."
  echo "exit-code=2" >> "$GITHUB_OUTPUT"
  exit 0
fi

if [[ "${INPUT_SOURCE:-pypi}" == "path" ]]; then
  # --isolated: a throw-away environment. A plain `uv run` would sync (and prune) whatever
  # environment the caller has active, removing their packages.
  runner=(uv run --quiet --isolated --frozen --project "$ACTION_ROOT" mcp-touchstone)
else
  spec="mcp-touchstone${INPUT_VERSION:+==$INPUT_VERSION}"
  runner=(uvx --quiet --from "$spec" mcp-touchstone)
fi

args=(run --report "sarif=${INPUT_SARIF:-mcp-touchstone.sarif}")
if [[ -n "${INPUT_FAIL_ON:-}" ]]; then args+=(--fail-on "$INPUT_FAIL_ON"); fi
if [[ -n "${INPUT_ARGS:-}" ]]; then
  mapfile -d '' -t extra < <(split "$INPUT_ARGS")
  args+=("${extra[@]}")
fi
if [[ -n "${INPUT_URL:-}" ]]; then args+=(--url "$INPUT_URL"); fi
if [[ -n "${INPUT_COMMAND:-}" ]]; then
  mapfile -d '' -t server < <(split "$INPUT_COMMAND")
  args+=(-- "${server[@]}")
fi

"${runner[@]}" "${args[@]}"
code=$?
echo "exit-code=$code" >> "$GITHUB_OUTPUT"
echo "sarif=${INPUT_SARIF:-mcp-touchstone.sarif}" >> "$GITHUB_OUTPUT"
exit 0
