# /// script
# requires-python = ">=3.12"
# ///
"""Almacén centralizado de tapado de placas/caras por proyecto (`trabajo/placas.json`).

Uso CLI:
  uv run herramientas/placas.py proyectos/<proyecto> listar
  uv run herramientas/placas.py proyectos/<proyecto> importar [montaje.txt] [--reemplazar]

Formato de `trabajo/placas.json`:
{
  "version": 1,
  "clips": {
    "clip.mp4": [
      {
        "ancho": 124,
        "alto": 86,
        "puntos": [[3.03, 0, 1250], [3.13, 0, 1250]],
        "desde": 1.2,
        "hasta": 6.0,
        "nota": "moto izquierda"
      }
    ]
  }
}

Para placas fijas (p. ej. fotos), `puntos` lleva un único elemento `[null, X, Y]`.
"""

from __future__ import annotations

import argparse
import json
import os
import threading
from pathlib import Path

PLACAS_VERSION = 1


def ruta_placas(proyecto: Path, personalizada: Path | None = None) -> Path:
    if personalizada is None:
        return proyecto / "trabajo" / "placas.json"
    return personalizada if personalizada.is_absolute() else proyecto / personalizada


def normalizar_clip(clip: str) -> str:
    return clip.replace("\\", "/").lstrip("./")


def parsear_opcion_tapar(opcion: str) -> dict:
    """Convierte `tapar=W,H/X,Y` o `tapar=W,H/SEG,X,Y/...` en un dict compatible con placas.json."""
    cuerpo = opcion[6:] if opcion.startswith("tapar=") else opcion
    tamano, *partes_puntos = cuerpo.split("/")
    ancho, alto = (int(n) for n in tamano.split(","))
    numeros = [[float(n) for n in p.split(",")] for p in partes_puntos]
    if len(numeros) == 1 and len(numeros[0]) == 2:
        puntos = [[None, numeros[0][0], numeros[0][1]]]
    elif all(len(n) == 3 for n in numeros):
        puntos = sorted(([t, x, y] for t, x, y in numeros), key=lambda p: p[0])
    else:
        raise ValueError(f"'{opcion}' necesita un centro X,Y o varios SEG,X,Y")
    return {"ancho": ancho, "alto": alto, "puntos": puntos}


def formatear_opcion_tapar(regla: dict) -> str:
    ancho, alto = int(regla["ancho"]), int(regla["alto"])
    puntos = regla["puntos"]
    if len(puntos) == 1 and puntos[0][0] is None:
        return f"tapar={ancho},{alto}/{puntos[0][1]:.0f},{puntos[0][2]:.0f}"
    tramos = "/".join(f"{float(t):.2f},{float(x):.0f},{float(y):.0f}" for t, x, y in puntos)
    return f"tapar={ancho},{alto}/{tramos}"


def firma_regla(ancho: int, alto: int, puntos: list) -> tuple:
    norm = tuple(
        (None if p[0] is None else round(float(p[0]), 3), round(float(p[1]), 1), round(float(p[2]), 1))
        for p in puntos
    )
    return (int(ancho), int(alto), norm)


def cargar_placas(proyecto: Path, archivo: Path | None = None) -> dict[str, list[dict]]:
    ruta = ruta_placas(proyecto, archivo)
    if not ruta.exists():
        return {}
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if isinstance(datos, dict) and isinstance(datos.get("clips"), dict):
        return {normalizar_clip(k): list(v) for k, v in datos["clips"].items() if isinstance(v, list)}
    return {}


def guardar_placas(proyecto: Path, clips: dict[str, list[dict]], archivo: Path | None = None) -> Path:
    ruta = ruta_placas(proyecto, archivo)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ordenados = {normalizar_clip(k): v for k, v in sorted(clips.items()) if v}
    contenido = json.dumps({"version": PLACAS_VERSION, "clips": ordenados}, ensure_ascii=False, indent=2)
    tmp = ruta.with_name(f".{ruta.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_text(contenido + "\n", encoding="utf-8")
        os.replace(tmp, ruta)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return ruta


def actualizar_clip(
    proyecto: Path,
    clip: str,
    nuevas: list[dict],
    *,
    desde: float | None = None,
    hasta: float | None = None,
    reemplazar: bool = False,
    archivo: Path | None = None,
) -> Path:
    """Guarda o actualiza reglas de tapado para `clip` en `trabajo/placas.json`.

    Si `reemplazar=False` y se pasa una ventana `(desde, hasta)`, reemplaza las reglas anteriores
    guardadas para esa misma ventana (evitando duplicados al re-correr seguir.py) y conserva las demás.
    """
    clips = cargar_placas(proyecto, archivo)
    clave = normalizar_clip(clip)
    existentes = [] if reemplazar else list(clips.get(clave, []))

    if not reemplazar and desde is not None and hasta is not None:
        existentes = [
            r
            for r in existentes
            if not (
                r.get("desde") is not None
                and r.get("hasta") is not None
                and abs(float(r["desde"]) - desde) < 0.05
                and abs(float(r["hasta"]) - hasta) < 0.05
            )
        ]

    vistos = {firma_regla(r["ancho"], r["alto"], r["puntos"]) for r in existentes}
    for regla in nuevas:
        f = firma_regla(regla["ancho"], regla["alto"], regla["puntos"])
        if f not in vistos:
            existentes.append(regla)
            vistos.add(f)

    clips[clave] = existentes
    return guardar_placas(proyecto, clips, archivo)


def reglas_para_toma(
    clips: dict[str, list[dict]],
    clip: str,
    desde_clip: float,
    hasta_clip: float | None,
) -> list[dict]:
    """Devuelve las reglas centralizadas aplicables a la ventana `[desde_clip, hasta_clip]` de `clip`."""
    reglas = clips.get(normalizar_clip(clip), [])
    if not reglas:
        return []
    salida = []
    for r in reglas:
        puntos = r.get("puntos") or []
        if not puntos:
            continue
        if puntos[0][0] is None:
            salida.append(r)
            continue
        t0, t1 = float(puntos[0][0]), float(puntos[-1][0])
        if hasta_clip is None or (t1 >= desde_clip - 0.05 and t0 <= hasta_clip + 0.05):
            salida.append(r)
    return salida


def _cmd_listar(proyecto: Path, archivo: Path | None) -> None:
    clips = cargar_placas(proyecto, archivo)
    if not clips:
        print(f"No hay reglas de placas en {ruta_placas(proyecto, archivo)}")
        return
    for clip, reglas in clips.items():
        print(f"{clip} ({len(reglas)} regla(s)):")
        for i, r in enumerate(reglas, 1):
            puntos = r["puntos"]
            if puntos[0][0] is None:
                tramo = f"fija ({puntos[0][1]:.0f},{puntos[0][2]:.0f})"
            else:
                tramo = f"{puntos[0][0]:.2f}–{puntos[-1][0]:.2f} s ({len(puntos)} pts)"
            nota = f" · {r['nota']}" if r.get("nota") else ""
            print(f"  {i}. {r['ancho']}x{r['alto']}  {tramo}{nota}")


def _cmd_importar(proyecto: Path, montaje: Path, reemplazar: bool, archivo: Path | None) -> None:
    import montar

    tomas, _ = montar.leer_montaje(montaje)
    clips = {} if reemplazar else cargar_placas(proyecto, archivo)
    agregadas = 0
    for toma in tomas:
        if not toma.tapar:
            continue
        clave = normalizar_clip(toma.archivo)
        lista = clips.setdefault(clave, [])
        vistos = {firma_regla(r["ancho"], r["alto"], r["puntos"]) for r in lista}
        for tapa in toma.tapar:
            puntos = [[p[0], p[1], p[2]] for p in tapa.puntos]
            f = firma_regla(tapa.ancho, tapa.alto, puntos)
            if f in vistos:
                continue
            regla = {"ancho": tapa.ancho, "alto": tapa.alto, "puntos": puntos, "origen": montaje.name}
            lista.append(regla)
            vistos.add(f)
            agregadas += 1
    destino = guardar_placas(proyecto, clips, archivo)
    print(f"Listo: {agregadas} regla(s) importada(s) desde {montaje.name} → {destino}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Gestiona trabajo/placas.json de un proyecto.")
    parser.add_argument("proyecto", type=Path)
    sub = parser.add_subparsers(dest="accion", required=True)

    p_listar = sub.add_parser("listar", help="mostrar las reglas guardadas")
    p_listar.add_argument("--archivo", type=Path, help="ruta alternativa a trabajo/placas.json")

    p_imp = sub.add_parser("importar", help="importar tapar=... desde un montaje*.txt hacia trabajo/placas.json")
    p_imp.add_argument("montaje", type=Path, nargs="?", help="archivo de montaje (por defecto montaje.txt)")
    p_imp.add_argument("--reemplazar", action="store_true", help="sobrescribir placas.json en vez de mezclar")
    p_imp.add_argument("--archivo", type=Path, help="ruta alternativa a trabajo/placas.json")

    args = parser.parse_args()
    if args.accion == "listar":
        _cmd_listar(args.proyecto, args.archivo)
    else:
        montaje = args.montaje or (args.proyecto / "montaje.txt")
        if not montaje.is_absolute() and not montaje.exists():
            montaje = args.proyecto / montaje
        _cmd_importar(args.proyecto, montaje, args.reemplazar, args.archivo)


if __name__ == "__main__":
    main()
