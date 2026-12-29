# /// script
# requires-python = ">=3.12"
# ///
"""Acelera (o ralentiza) el audio de una canción y reescala su `cancion.json` de forma reproducible.

Uso:
  uv run herramientas/acelerar.py proyectos/<proyecto> FACTOR
                                  [--cancion trabajo/cancion.json]
                                  [--audio RUTA_AUDIO]
                                  [--salida trabajo/cancion_rapida.json]
                                  [--audio-salida trabajo/cancion_rapida.wav]
                                  [--tono]

Por defecto conserva el tono usando filtros `atempo` de FFmpeg encadenados (válido para cualquier
factor > 0). Con `--tono`, cambia velocidad y tono a la vez (estilo "sped up" / vinilo).
Reescala `duracion`, `bpm`, `golpes`, `frases` y `secciones` con exactitud para que `montar.py`
corte sobre la cuadrícula acelerada sin volver a correr `librosa`.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

from medios import resolver_audio_cancion, ruta_relativa_proyecto


def filtro_atempo(factor: float) -> str:
    """Construye una cadena de filtros `atempo` dentro del rango soportado [0.5, 2.0]."""
    if factor <= 0:
        raise ValueError("El factor de velocidad debe ser mayor que 0")
    partes = []
    restante = factor
    while restante > 2.0:
        partes.append("atempo=2.0")
        restante /= 2.0
    while restante < 0.5:
        partes.append("atempo=0.5")
        restante /= 0.5
    partes.append(f"atempo={restante:.6f}")
    return ",".join(partes)


def frecuencia_muestreo(audio: Path) -> int:
    salida = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=sample_rate",
            "-of",
            "csv=p=0",
            str(audio),
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    return int(salida) if salida.isdigit() else 44100


def acelerar_audio(origen: Path, destino: Path, factor: float, cambiar_tono: bool = False) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    if cambiar_tono:
        sr = frecuencia_muestreo(origen)
        filtro = f"asetrate={sr * factor:.2f},aresample={sr}"
    else:
        filtro = filtro_atempo(factor)

    tmp = destino.with_name(f".{destino.stem}.{os.getpid()}.{threading.get_ident()}.tmp{destino.suffix}")
    try:
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-i", str(origen), "-vn", "-af", filtro, str(tmp)],
            check=True,
        )
        os.replace(tmp, destino)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def reescalar_analisis(
    datos: dict,
    audio_nuevo: Path,
    factor: float,
    cambiar_tono: bool = False,
    proyecto: Path | None = None,
) -> dict:
    """Devuelve una copia del JSON de `cancion.py` reescalada por `factor`."""
    if factor <= 0:
        raise ValueError("El factor de velocidad debe ser mayor que 0")

    def esc(t: float) -> float:
        return round(float(t) / factor, 4)

    nuevo = dict(datos)
    nuevo["cancion"] = (
        ruta_relativa_proyecto(audio_nuevo, proyecto) if proyecto is not None else str(audio_nuevo.resolve())
    )
    nuevo["cancion_origen"] = datos.get("cancion")
    nuevo["factor_velocidad"] = factor
    nuevo["cambio_tono"] = cambiar_tono
    nuevo["duracion"] = esc(datos["duracion"])
    nuevo["bpm"] = round(float(datos["bpm"]) * factor, 4)
    nuevo["golpes"] = [esc(g) for g in datos["golpes"]]
    nuevo["frases"] = [{**f, "inicio": esc(f["inicio"]), "fin": esc(f["fin"])} for f in datos.get("frases", [])]
    nuevo["secciones"] = [{**s, "inicio": esc(s["inicio"]), "fin": esc(s["fin"])} for s in datos.get("secciones", [])]
    return nuevo


def resolver_ruta(proyecto: Path, ruta: Path) -> Path:
    if ruta.is_absolute() or ruta.exists():
        return ruta
    return proyecto / ruta


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Acelera audio y reescala cancion.json.")
    parser.add_argument("proyecto", type=Path)
    parser.add_argument("factor", type=float, help="factor de velocidad (p. ej. 1.25 = 125 %%)")
    parser.add_argument("--cancion", type=Path, default=Path("trabajo/cancion.json"),
                        help="análisis original (por defecto trabajo/cancion.json)")
    parser.add_argument("--audio", type=Path, help="audio original (por defecto el campo 'cancion' del JSON)")
    parser.add_argument("--salida", type=Path, help="JSON resultante (por defecto trabajo/cancion_rapida.json)")
    parser.add_argument("--audio-salida", type=Path, help="WAV resultante (por defecto mismo nombre que --salida con .wav)")
    parser.add_argument("--tono", action="store_true", help="subir/bajar el tono junto con la velocidad")
    args = parser.parse_args()

    if args.factor <= 0:
        sys.exit("El factor debe ser mayor que 0 (p. ej. 1.25).")

    proyecto = args.proyecto
    ruta_json_orig = resolver_ruta(proyecto, args.cancion)
    if not ruta_json_orig.exists():
        sys.exit(f"No existe el análisis de canción: {ruta_json_orig}")
    datos = json.loads(ruta_json_orig.read_text(encoding="utf-8"))

    audio_orig = resolver_ruta(proyecto, args.audio) if args.audio else resolver_audio_cancion(proyecto, datos["cancion"])
    if not audio_orig.exists():
        sys.exit(f"No existe el audio original: {audio_orig}")

    salida_json = resolver_ruta(proyecto, args.salida) if args.salida else (proyecto / "trabajo" / "cancion_rapida.json")
    salida_audio = (
        resolver_ruta(proyecto, args.audio_salida)
        if args.audio_salida
        else salida_json.with_suffix(".wav")
    )

    acelerar_audio(audio_orig, salida_audio, args.factor, cambiar_tono=args.tono)
    reescalado = reescalar_analisis(datos, salida_audio, args.factor, cambiar_tono=args.tono, proyecto=proyecto)

    salida_json.parent.mkdir(parents=True, exist_ok=True)
    tmp = salida_json.with_name(f".{salida_json.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_text(json.dumps(reescalado, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        os.replace(tmp, salida_json)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise

    modo = "con cambio de tono" if args.tono else "manteniendo tono (atempo)"
    print(f"Audio ({args.factor:.2f}x, {modo}): {salida_audio}")
    print(f"BPM: {datos['bpm']:.2f} → {reescalado['bpm']:.2f} · Duración: {datos['duracion']:.2f}s → {reescalado['duracion']:.2f}s")
    print(f"Listo: {salida_json}")


if __name__ == "__main__":
    main()
