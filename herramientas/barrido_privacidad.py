# /// script
# requires-python = ">=3.12"
# ///
"""Barrido de privacidad: busca datos personales antes de que entren en git.

El repositorio es público y cualquier dato en un commit sobrevive al borrado del archivo.
Corre automáticamente en:
  - hook `.githooks/pre-commit` (archivos en staging)
  - hook `.githooks/commit-msg` (mensaje del commit)
  - CI en cada push (`--todo`, solo patrones; la lista de nombres nunca sale de `privado/`)

Uso:
  uv run herramientas/barrido_privacidad.py                     # revisa el índice (staging)
  uv run herramientas/barrido_privacidad.py --mensaje ARCHIVO   # revisa el mensaje del commit
  uv run herramientas/barrido_privacidad.py --todo              # revisa todos los archivos versionados
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

LISTA_NOMBRES = Path("privado/barrido-nombres.txt")
OMITIR = {"herramientas/barrido_privacidad.py"}


def git_bytes(*args: str) -> bytes:
    return subprocess.run(["git", *args], capture_output=True, check=True).stdout


def git_text(*args: str) -> str:
    return git_bytes(*args).decode("utf-8", errors="replace")


def cargar_nombres(ruta: Path) -> list[str]:
    if not ruta.exists():
        return []
    return [
        linea.strip()
        for linea in ruta.read_text(encoding="utf-8").splitlines()
        if linea.strip() and not linea.strip().startswith("#")
    ]


def construir_reglas(nombres: list[str]) -> list[tuple[str, re.Pattern[str]]]:
    reglas: list[tuple[str, re.Pattern[str]]] = []
    if nombres:
        patron = r"(?<!\w)(?:" + "|".join(re.escape(n) for n in nombres) + r")(?!\w)"
        reglas.append(("nombres o lugares privados", re.compile(patron, re.IGNORECASE | re.UNICODE)))
    reglas.extend(
        [
            (
                "correos personales",
                re.compile(r"[\w.%+-]+@(?:gmail|hotmail|outlook|yahoo|icloud|proton)\.[a-z]{2,}", re.IGNORECASE),
            ),
            ("IPs de red local", re.compile(r"\b192\.168\.\d{1,3}\.\d{1,3}\b")),
            (
                "rutas locales de usuario",
                re.compile(r"(?:[A-Za-z]:[\\/]+Users|/(?:home|Users))[\\/]+(?!<)[A-Za-z0-9._-]+"),
            ),
            (
                "archivos de medios personales",
                re.compile(r"WhatsApp (?:Image|Video) 20\d\d-|(?:video|photo)_20\d\d-\d\d-\d\d_\d\d-\d\d-\d\d"),
            ),
            (
                "rastro de herramienta en commit",
                re.compile(r"Co-Authored-By|Generated with", re.IGNORECASE),
            ),
        ]
    )
    return reglas


def escanear(
    origen: str,
    texto: str,
    reglas: list[tuple[str, re.Pattern[str]]],
    en_ci: bool,
    hallazgos: list[str],
) -> None:
    lineas = texto.splitlines()
    for etiqueta, patron in reglas:
        coincidencias = []
        for num, linea in enumerate(lineas, 1):
            if "barrido:permitido" in linea:
                continue
            if patron.search(linea):
                coincidencias.append(f"línea {num}" if en_ci else f"{num}: {linea.strip()}")
        if coincidencias:
            detalle = "\n".join(f"    {c}" for c in coincidencias[:3])
            hallazgos.append(f"  {origen} — {etiqueta}:\n{detalle}")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

    args = sys.argv[1:]
    if not args:
        modo, archivo_msg = "--indice", None
    elif args == ["--todo"]:
        modo, archivo_msg = "--todo", None
    elif len(args) == 2 and args[0] == "--mensaje":
        modo, archivo_msg = "--mensaje", Path(args[1])
    else:
        sys.exit("Uso: uv run herramientas/barrido_privacidad.py [--mensaje ARCHIVO | --todo]")

    raiz = Path(git_text("rev-parse", "--show-toplevel").strip())
    os.chdir(raiz)

    en_ci = bool(os.environ.get("CI"))
    nombres = cargar_nombres(LISTA_NOMBRES)
    reglas = construir_reglas(nombres)
    hallazgos: list[str] = []
    revisados = 0

    if modo == "--mensaje":
        assert archivo_msg is not None
        mensaje = "\n".join(
            linea for linea in archivo_msg.read_text(encoding="utf-8").splitlines() if not linea.startswith("#")
        )
        escanear("mensaje del commit", mensaje, reglas, en_ci, hallazgos)
        revisados = 1
    else:
        if modo == "--todo":
            rutas = [r for r in git_text("ls-files", "-z").split("\0") if r]
        else:
            rutas = [
                r
                for r in git_text("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z").split("\0")
                if r
            ]

        for ruta in rutas:
            if ruta in OMITIR:
                continue
            if modo == "--todo" and not Path(ruta).exists():
                continue
            contenido = Path(ruta).read_bytes() if modo == "--todo" else git_bytes("show", f":{ruta}")
            if b"\x00" in contenido:
                continue
            escanear(ruta, contenido.decode("utf-8", errors="replace"), reglas, en_ci, hallazgos)
            revisados += 1

    if hallazgos:
        print("BARRIDO DE PRIVACIDAD: hay datos personales en lo que ibas a versionar.\n", file=sys.stderr)
        print("\n".join(hallazgos), file=sys.stderr)
        print(
            "\nSustituye los datos personales por ejemplos genéricos inventados."
            "\nSi es un falso positivo en documentación, añade 'barrido:permitido' al final de esa línea.",
            file=sys.stderr,
        )
        sys.exit(1)

    if modo != "--mensaje":
        print(f"Barrido limpio: {revisados} archivo(s) revisado(s).")
        if not nombres:
            if en_ci:
                print("Sin lista local de nombres (en CI solo se buscan patrones).")
            else:
                print(f"AVISO: falta {LISTA_NOMBRES}, así que no se buscaron nombres propios.")


if __name__ == "__main__":
    main()
