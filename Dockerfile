# Relay rendezvous server only (see docs/PROTOCOL.md). The relay needs
# just the Python standard library and cryptography; relay_main.py
# imports nothing else, so the host's av/numpy are not installed here.
FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir "cryptography>=43"

COPY agent/remotecontrol/__init__.py \
     agent/remotecontrol/crypto.py \
     agent/remotecontrol/protocol.py \
     agent/remotecontrol/relay.py \
     agent/remotecontrol/relay_main.py \
     ./remotecontrol/

USER nobody

EXPOSE 47801/udp

CMD ["python", "-m", "remotecontrol.relay_main", "--bind", "0.0.0.0", "--port", "47801"]
