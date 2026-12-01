# mcp-touchstone in a container: `docker run --rm IMAGE run --url http://host:8000/mcp`.
# Base images are pinned by digest (Dependabot proposes updates). The tool runs as a non-root user.
# Testing a stdio server needs that server inside this image (FROM this image, add it); the
# --mode sandbox option needs the host's Docker socket and is meant for running on the host.

FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim@sha256:e5b65587bce7de595f299855d7385fe7fca39b8a74baa261ba1b7147afa78e58 AS build
WORKDIR /src
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY src ./src
RUN uv build --wheel --out-dir /dist \
    && uv export --frozen --no-dev --no-emit-project --format requirements-txt -o /dist/requirements.txt

FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
COPY --from=build /dist /dist
# Dependencies exactly as locked in uv.lock, hashes checked; then the tool itself without deps.
RUN pip install --no-cache-dir --require-hashes -r /dist/requirements.txt \
    && pip install --no-cache-dir --no-deps /dist/*.whl && rm -rf /dist \
    && useradd --create-home --uid 10001 touchstone
USER touchstone
WORKDIR /work
ENTRYPOINT ["mcp-touchstone"]
CMD ["--help"]
