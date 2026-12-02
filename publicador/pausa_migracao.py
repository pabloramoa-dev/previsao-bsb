"""Conexão verificada obrigatória; pausa encerrada pelo titular em 02/12/2026."""

import argparse
import hashlib
import os
import subprocess
from datetime import datetime, timedelta, timezone


def _tag():
    conta = os.environ.get("IG_USER_ID", "").strip()
    if not conta.isdecimal():
        raise RuntimeError("IG_USER_ID ausente ou inválido")
    identificador = hashlib.sha256(conta.encode()).hexdigest()[:24]
    return f"tempobsb-conexao-{identificador}"


def _buscar(tag):
    ref = f"refs/tags/{tag}"
    return subprocess.run(
        ["git", "fetch", "--quiet", "--no-tags", "origin", f"{ref}:{ref}"],
        capture_output=True,
    ).returncode == 0


def registrar_conexao():
    """Chamado somente depois da verificação da conta pela Meta."""
    tag = _tag()
    if _buscar(tag):
        return
    instante = datetime.now(timezone.utc).isoformat()
    subprocess.run(
        ["git", "-c", "user.name=github-actions[bot]",
         "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
         "tag", "-a", tag, "-m", instante],
        check=True,
    )
    subprocess.run(["git", "push", "origin", f"refs/tags/{tag}"], check=True)
    print(f"Conexão confirmada em {instante}. Publicação liberada após verificação da conta.")


def exigir_liberacao():
    tag = _tag()
    if not _buscar(tag):
        raise RuntimeError("Publicação suspensa: conexão com @tempobsb ainda não registrada")
    texto = subprocess.check_output(
        ["git", "for-each-ref", "--format=%(contents:subject)", f"refs/tags/{tag}"],
        text=True,
    ).strip()
    conexao = datetime.fromisoformat(texto)
    if conexao.tzinfo is None:
        raise RuntimeError("Horário da conexão sem fuso")
    liberacao = conexao + timedelta(days=0)
    if datetime.now(timezone.utc) < liberacao:
        raise RuntimeError(f"Publicação suspensa até {liberacao.isoformat()}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--registrar", action="store_true")
    if parser.parse_args().registrar:
        registrar_conexao()
    else:
        exigir_liberacao()
