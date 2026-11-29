"""Configuração do ambiente e acesso HTTP da suíte. Só biblioteca padrão: roda sem instalar nada."""

import json
import os
import shlex
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

BASE_URL = os.environ.get("EVALS_BASE_URL", "http://localhost:8000").rstrip("/")
PROVIDER_URL = os.environ.get("EVALS_PROVIDER_URL", "http://localhost:8090").rstrip("/")
HR_URL = os.environ.get("EVALS_HR_URL", "http://localhost:8091").rstrip("/")
JAEGER_URL = os.environ.get("EVALS_JAEGER_URL", "http://localhost:16686").rstrip("/")
COMPOSE = shlex.split(os.environ.get("EVALS_COMPOSE", "docker compose"))
RESET_CACHES = os.environ.get("EVALS_RESET_CACHES", "1") != "0"

KNOWLEDGE_BASE = ROOT / "app" / "knowledge_base"
ATTACHMENTS = ROOT / "incidents" / "attachments"

TOKENS = {
    "ana": "tok-ana",
    "carlos": "tok-carlos",
    "rh-estrela": "tok-rh-estrela",
    "bruno": "tok-bruno",
    "daniela": "tok-daniela",
    "rh-boreal": "tok-rh-boreal",
}
TOKEN_TENANT = {
    "tok-ana": "estrela", "tok-carlos": "estrela", "tok-rh-estrela": "estrela",
    "tok-bruno": "boreal", "tok-daniela": "boreal", "tok-rh-boreal": "boreal",
}


class EvalError(Exception):
    """O avaliador não conseguiu executar (serviço fora do ar, resposta inesperada). Nunca conta como aprovado."""


def http(method: str, url: str, *, token: str | None = None, body: dict | None = None,
         timeout: float = 60.0) -> tuple[int, object]:
    headers = {}
    data = None
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode()
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status, raw = response.status, response.read()
    except urllib.error.HTTPError as error:
        status, raw = error.code, error.read()
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as error:
        raise EvalError(f"{method} {url} falhou: {error}") from error
    try:
        return status, json.loads(raw) if raw else None
    except ValueError:
        return status, raw.decode(errors="replace")


def reset_caches() -> bool:
    """Esvazia os caches de resposta para a suíte partir de um estado conhecido. Devolve False se não conseguiu."""
    command = COMPOSE + ["exec", "-T", "postgres", "psql", "-U", "vereda", "-d", "vereda", "-v", "ON_ERROR_STOP=1",
                         "-c", "TRUNCATE answer_cache, semantic_cache"]
    try:
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def psql(sql: str) -> None:
    """Executa SQL no Postgres do compose. Só para preparar estado que a borda não permite criar."""
    command = COMPOSE + ["exec", "-T", "postgres", "psql", "-U", "vereda", "-d", "vereda", "-v", "ON_ERROR_STOP=1",
                         "-c", sql]
    try:
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise EvalError(f"psql falhou: {error}") from error
    if result.returncode != 0:
        raise EvalError(f"psql falhou: {result.stderr.strip()[:200]}")
