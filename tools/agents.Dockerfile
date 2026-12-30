FROM node:24-bookworm-slim@sha256:57701ab7c5e907b8a28c043c4ae5dad66156fc2016bc05602f07d688cf2c0202 AS node
FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
COPY --from=node /usr/local/ /usr/local/
RUN npm install -g --no-audit --no-fund --fetch-retries=2 @openai/codex@0.177.4 @deepseek-ai/dsh@0.3.0-rc.2
RUN npm install -g --no-audit --no-fund --fetch-retries=2 @earendil-works/pi-coding-agent@1.10.0 @opencode/cli@2.5.1 @anthropic-ai/claude-code@2.1.347
USER 65534:65534
WORKDIR /tmp
ENTRYPOINT ["python","-B","/runner/fixture_cli.py"]
