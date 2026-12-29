# /// script
# requires-python = ">=3.12"
# ///
"""Metadatos de medios vía ffprobe con caché persistente en `trabajo/probe_cache.json`.

Una sola llamada a ffprobe por archivo obtiene dimensiones (con rotación aplicada), duración,
fps reales (`avg_frame_rate` con fallback a `r_frame_rate`) y si tiene pista de audio.
El caché se valida por ruta relativa al proyecto + tamaño + `mtime_ns` y es seguro para uso
concurrente desde múltiples hilos.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
from pathlib import Path

CACHE_VERSION = 1


def ruta_relativa_proyecto(ruta: Path, proyecto: Path) -> str:
    """Devuelve ruta POSIX relativa al proyecto si vive dentro de él; si no, la ruta absoluta."""
    resuelta = ruta.resolve()
    try:
        return resuelta.relative_to(proyecto.resolve()).as_posix()
    except ValueError:
        return str(resuelta)


def resolver_audio_cancion(proyecto: Path, valor: str) -> Path:
    """Resuelve el campo `cancion` de `cancion*.json`, soportando rutas relativas y rutas absolutas movidas."""
    ruta = Path(valor)
    if not ruta.is_absolute():
        return (proyecto / ruta).resolve()
    if ruta.exists():
        return ruta
    partes = ruta.parts
    for carpeta in ("musica", "trabajo", "originales"):
        if carpeta in partes:
            idx = len(partes) - 1 - partes[::-1].index(carpeta)
            candidata = proyecto.joinpath(*partes[idx:])
            if candidata.exists():
                return candidata.resolve()
    for carpeta in ("musica", "trabajo"):
        candidata = proyecto / carpeta / ruta.name
        if candidata.exists():
            return candidata.resolve()
    return ruta


def _parsear_fps(valor: str | None) -> float:
    if not valor:
        return 0.0
    num, _, den = valor.partition("/")
    try:
        n, d = int(num), int(den) if den else 1
    except ValueError:
        return 0.0
    return n / d if d else 0.0


def consultar_ffprobe(archivo: Path) -> dict:
    """Consulta metadatos de video/foto y presencia de audio en una sola llamada a ffprobe."""
    salida = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_type,width,height,avg_frame_rate,r_frame_rate:stream_side_data=rotation",
            "-of",
            "json",
            str(archivo),
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    datos = json.loads(salida)
    streams = datos.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), streams[0])
    ancho, alto = int(video["width"]), int(video["height"])
    rotacion = next((d["rotation"] for d in video.get("side_data_list", []) if "rotation" in d), 0)
    if abs(int(rotacion)) in (90, 270):
        ancho, alto = alto, ancho
    fps = _parsear_fps(video.get("avg_frame_rate")) or _parsear_fps(video.get("r_frame_rate"))
    tiene_audio = any(s.get("codec_type") == "audio" for s in streams)
    return {
        "duracion": float(datos.get("format", {}).get("duration", 0) or 0),
        "ancho": ancho,
        "alto": alto,
        "vertical": alto > ancho,
        "fps": fps,
        "tiene_audio": tiene_audio,
    }


class CacheProbe:
    """Caché thread-safe de metadatos ffprobe persistido en `<proyecto>/trabajo/probe_cache.json`."""

    def __init__(self, proyecto: Path, archivo: Path | None = None):
        self.proyecto = proyecto.resolve()
        self.archivo = archivo or (self.proyecto / "trabajo" / "probe_cache.json")
        self._lock = threading.Lock()
        self._modificado = False
        self._entradas: dict[str, dict] = {}
        self._cargar()

    def _cargar(self) -> None:
        if not self.archivo.exists():
            return
        try:
            datos = json.loads(self.archivo.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if (
            isinstance(datos, dict)
            and datos.get("version") == CACHE_VERSION
            and isinstance(datos.get("entradas"), dict)
        ):
            self._entradas = datos["entradas"]

    def _clave(self, ruta: Path) -> str:
        resuelta = ruta.resolve()
        try:
            return resuelta.relative_to(self.proyecto).as_posix()
        except ValueError:
            return resuelta.as_posix()

    def probar(self, ruta: Path) -> dict:
        st = ruta.stat()
        clave = self._clave(ruta)
        with self._lock:
            entrada = self._entradas.get(clave)
            if (
                entrada
                and entrada.get("tamano") == st.st_size
                and entrada.get("mtime_ns") == st.st_mtime_ns
                and isinstance(entrada.get("datos"), dict)
            ):
                return dict(entrada["datos"])

        datos = consultar_ffprobe(ruta)
        with self._lock:
            self._entradas[clave] = {
                "tamano": st.st_size,
                "mtime_ns": st.st_mtime_ns,
                "datos": datos,
            }
            self._modificado = True
        return dict(datos)

    def guardar(self) -> None:
        with self._lock:
            if not self._modificado:
                return
            self.archivo.parent.mkdir(parents=True, exist_ok=True)
            contenido = json.dumps(
                {"version": CACHE_VERSION, "entradas": dict(sorted(self._entradas.items()))},
                ensure_ascii=False,
                indent=1,
            )
            tmp = self.archivo.with_name(f".{self.archivo.name}.{os.getpid()}.{threading.get_ident()}.tmp")
            try:
                tmp.write_text(contenido, encoding="utf-8")
                os.replace(tmp, self.archivo)
            except BaseException:
                tmp.unlink(missing_ok=True)
                raise
            self._modificado = False

    def __enter__(self) -> CacheProbe:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.guardar()
