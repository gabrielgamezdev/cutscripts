# /// script
# requires-python = ">=3.12"
# ///
"""Descarga y cachea la geometría por carretera de una ruta usando OSRM (`trabajo/ruta_osrm.json`).

Uso:
  uv run herramientas/ruta.py proyectos/<proyecto> LON,LAT LON,LAT [LON,LAT ...]
                              [--latlon] [--perfil driving|bike|foot]
                              [--salida trabajo/ruta_osrm.json] [--forzar]

Guarda el JSON estándar de OSRM (`routes[0].geometry.coordinates`) compatible con `capas.Mapa`
y con los scripts del proyecto (p. ej. `experimentos.py`). Si el archivo ya existe para los
mismos puntos y perfil, se reutiliza sin consultar red (salvo que se pase `--forzar`).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import urllib.request
from pathlib import Path

OSRM_BASE = "https://router.project-osrm.org/route/v1"
USER_AGENT = "cutscripts-personal/1.0"


def parsear_punto(texto: str, latlon: bool = False) -> tuple[float, float]:
    partes = [p.strip() for p in texto.split(",")]
    if len(partes) != 2:
        raise ValueError(f"Punto inválido '{texto}': se esperaba 'lon,lat'")
    a, b = float(partes[0]), float(partes[1])
    lon, lat = (b, a) if latlon else (a, b)
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise ValueError(f"Coordenadas fuera de rango en '{texto}': lon={lon}, lat={lat}")
    return (round(lon, 6), round(lat, 6))


def _meta_consulta(puntos: list[tuple[float, float]], perfil: str) -> dict:
    return {"perfil": perfil, "puntos": [[lon, lat] for lon, lat in puntos]}


def obtener_ruta_osrm(
    puntos: list[tuple[float, float]],
    destino: Path,
    *,
    perfil: str = "driving",
    forzar: bool = False,
    timeout: int = 30,
) -> dict:
    """Devuelve el JSON de OSRM desde caché si coincide la consulta, o lo descarga y guarda atómicamente."""
    if len(puntos) < 2:
        raise ValueError("Se necesitan al menos 2 puntos para calcular una ruta.")
    meta = _meta_consulta(puntos, perfil)

    if not forzar and destino.exists():
        try:
            cacheado = json.loads(destino.read_text(encoding="utf-8"))
            if (
                isinstance(cacheado, dict)
                and cacheado.get("code") == "Ok"
                and cacheado.get("routes")
                and (cacheado.get("_consulta") is None or cacheado.get("_consulta") == meta)
            ):
                return cacheado
        except (OSError, json.JSONDecodeError):
            pass

    coords = ";".join(f"{lon},{lat}" for lon, lat in puntos)
    url = f"{OSRM_BASE}/{perfil}/{coords}?overview=full&geometries=geojson"
    pedido = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(pedido, timeout=timeout) as resp:
        datos = json.loads(resp.read().decode("utf-8"))

    if datos.get("code") != "Ok" or not datos.get("routes"):
        raise RuntimeError(f"OSRM devolvió error: {datos.get('code')} ({datos.get('message', '')})")

    datos["_consulta"] = meta
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_name(f".{destino.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, destino)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return datos


def extraer_coordenadas(datos: dict) -> list[tuple[float, float]]:
    return [tuple(p) for p in datos["routes"][0]["geometry"]["coordinates"]]


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Descarga y cachea una ruta de OSRM para mapas.")
    parser.add_argument("proyecto", type=Path)
    parser.add_argument("puntos", nargs="+", help="puntos de paso en formato LON,LAT (o LAT,LON con --latlon)")
    parser.add_argument("--latlon", action="store_true", help="interpretar puntos como LAT,LON (formato Google Maps)")
    parser.add_argument("--perfil", choices=("driving", "bike", "foot"), default="driving")
    parser.add_argument("--salida", type=Path, help="ruta de caché (por defecto trabajo/ruta_osrm.json)")
    parser.add_argument("--forzar", action="store_true", help="ignorar caché y consultar OSRM de nuevo")
    args = parser.parse_args()

    try:
        puntos = [parsear_punto(p, latlon=args.latlon) for p in args.puntos]
    except ValueError as e:
        sys.exit(str(e))

    destino = args.salida or (args.proyecto / "trabajo" / "ruta_osrm.json")
    if not destino.is_absolute() and not str(destino).startswith(str(args.proyecto)):
        destino = args.proyecto / destino

    ya_existia = destino.exists() and not args.forzar
    datos = obtener_ruta_osrm(puntos, destino, perfil=args.perfil, forzar=args.forzar)
    ruta = datos["routes"][0]
    coords = ruta["geometry"]["coordinates"]
    km = ruta.get("distance", 0) / 1000
    mins = ruta.get("duration", 0) / 60
    origen = "caché" if ya_existia else "OSRM"
    print(f"Ruta ({origen}, {args.perfil}): {km:.1f} km · ~{mins:.0f} min · {len(coords)} puntos")
    print(f"Listo: {destino}")


if __name__ == "__main__":
    main()
