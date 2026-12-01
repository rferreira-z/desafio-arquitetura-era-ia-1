"""Cria (ou atualiza) as chaves virtuais do gateway sem passo manual.

Roda dentro do container do gateway, depois que o LiteLLM responde. Lê gateway/keys.json, cria cada
chave com o valor declarado via /key/generate e, se ela já existir no banco (reinício do gateway),
reaplica orçamento, limites e modelos via /key/update. É idempotente.
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:4000"
MASTER = os.environ["LITELLM_MASTER_KEY"]
KEYS_FILE = os.environ.get("GATEWAY_KEYS_FILE", "/gateway/keys.json")


def call(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(f"{BASE}{path}", data=data, method=method, headers={
        "Authorization": f"Bearer {MASTER}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"{}")


def wait_ready(deadline: float) -> None:
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{BASE}/health/readiness", timeout=5) as response:
                if json.loads(response.read()).get("db") == "connected":
                    return
        except Exception:
            pass
        time.sleep(2)
    sys.exit("bootstrap: o gateway não ficou pronto a tempo")


def resolve(value: str) -> str:
    return os.environ[value[4:]] if value.startswith("env:") else value


def main() -> None:
    wait_ready(time.time() + 300)
    spec = json.load(open(KEYS_FILE, encoding="utf-8"))
    for item in spec["keys"]:
        body = {k: v for k, v in item.items() if not k.startswith("_")}
        body["key"] = resolve(body["key"])
        status, _ = call("GET", f"/key/info?key={body['key']}")
        if status == 200:
            status, answer = call("POST", "/key/update", body)
            action = "atualizada"
        else:
            status, answer = call("POST", "/key/generate", body)
            action = "criada"
        if status != 200:
            sys.exit(f"bootstrap: falha na chave {body['key_alias']}: {status} {answer}")
        print(f"bootstrap: chave {body['key_alias']} {action}", flush=True)


if __name__ == "__main__":
    main()
