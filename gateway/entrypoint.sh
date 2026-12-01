#!/bin/sh
# Sobe o LiteLLM Proxy e, quando ele responde, cria as chaves virtuais (bootstrap_keys.py).
# O healthcheck do serviço só passa depois que as chaves existem (/tmp/keys-ready), então a
# aplicação nunca sobe antes de a chave dela existir no gateway.
set -e
rm -f /tmp/keys-ready
litellm --config /gateway/config.yaml --port 4000 &
LITELLM_PID=$!
python /gateway/bootstrap_keys.py && touch /tmp/keys-ready
wait $LITELLM_PID
