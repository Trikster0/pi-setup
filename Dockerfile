FROM node:22-bookworm-slim

# Версия pi фиксируется: 1.5.0 — та, под которую написаны обвязка и тесты.
ARG PI_VERSION=1.5.0

ENV PI_CODING_AGENT_DIR=/opt/pi-config \
    PI_CODING_AGENT_SESSION_DIR=/state/sessions \
    PI_SKIP_VERSION_CHECK=1 \
    DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
      bash ca-certificates curl fd-find git less openssh-client python3 python3-venv ripgrep tmux \
    && rm -rf /var/lib/apt/lists/*

RUN npm install -g --ignore-scripts --no-fund --no-audit \
      "@earendil-works/pi-coding-agent@${PI_VERSION}"

# Обвязка: агенты, скиллы, расширения, настройки.
COPY config/ /opt/pi-config/
ENV PI_SCENARIO_PYTHON=/opt/pi-scenarios/bin/python
RUN python3 -m venv /opt/pi-scenarios \
    && "$PI_SCENARIO_PYTHON" -m pip install --no-cache-dir \
       -r /opt/pi-config/skills/dev-pipeline/scripts/scenario-requirements.txt

# node_modules расширения указывает в пакеты самого pi; затем ставим npm-пакеты из settings.json.
RUN ln -sfn "$(npm root -g)/@earendil-works/pi-coding-agent/node_modules" \
      /opt/pi-config/extensions/dev-pipeline/node_modules \
    && pi update --extensions

WORKDIR /workspace
ENTRYPOINT ["pi"]
