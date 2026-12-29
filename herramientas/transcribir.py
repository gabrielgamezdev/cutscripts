# /// script
# requires-python = ">=3.12"
# dependencies = ["faster-whisper"]
# ///
"""Transcribe la letra o voz de una canción/clip con timestamps por palabra (faster-whisper).

Uso:
  uv run herramientas/transcribir.py proyectos/<proyecto> [audio]
                                     [--modelo base] [--idioma es|en]
                                     [--salida trabajo/letra.txt] [--json trabajo/letra.json]
                                     [--dispositivo auto|cpu|cuda]

Sin ruta de audio, usa el único archivo de audio en `musica/`.
El texto de salida sigue el formato usado en los proyectos:
    0.76    2.86  Debería ser feriado
          Debería@0.76 ser@1.44 feriado@1.78
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

AUDIO = {".mp3", ".m4a", ".wav", ".flac", ".aac", ".ogg", ".opus", ".mp4", ".webm", ".mkv", ".mov"}


def buscar_audio(proyecto: Path) -> Path:
    carpeta = proyecto / "musica"
    candidatas = [a for a in carpeta.iterdir() if a.is_file() and a.suffix.lower() in AUDIO]
    if len(candidatas) != 1:
        sys.exit(f"Esperaba un solo archivo de audio en {carpeta} y hay {len(candidatas)}: indica la ruta.")
    return candidatas[0]


def a_wav_16k(origen: Path, destino: Path) -> None:
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-i", str(origen), "-vn", "-ac", "1", "-ar", "16000", str(destino)],
        check=True,
    )


def cargar_modelo(nombre: str, dispositivo: str, compute_type: str | None):
    from faster_whisper import WhisperModel

    if dispositivo == "auto":
        try:
            return WhisperModel(nombre, device="cuda", compute_type=compute_type or "float16"), "cuda"
        except Exception:
            return WhisperModel(nombre, device="cpu", compute_type=compute_type or "int8"), "cpu"
    tipo = compute_type or ("float16" if dispositivo == "cuda" else "int8")
    return WhisperModel(nombre, device=dispositivo, compute_type=tipo), dispositivo


def escribir_atomico(ruta: Path, contenido: str) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_name(f".{ruta.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_text(contenido, encoding="utf-8")
        os.replace(tmp, ruta)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Transcribe audio con timestamps por palabra (faster-whisper).")
    parser.add_argument("proyecto", type=Path)
    parser.add_argument("audio", type=Path, nargs="?", help="archivo de audio/video (por defecto el único de musica/)")
    parser.add_argument("--modelo", default="base", help="tamaño de modelo Whisper (por defecto: base)")
    parser.add_argument("--idioma", help="código de idioma ISO (p. ej. es, en); si se omite, autodetecta")
    parser.add_argument("--salida", type=Path, help="archivo .txt de salida (por defecto trabajo/letra.txt)")
    parser.add_argument("--json", dest="salida_json", type=Path, help="guardar también JSON estructurado")
    parser.add_argument("--dispositivo", choices=("auto", "cpu", "cuda"), default="auto")
    parser.add_argument("--compute-type", help="precisión CTranslate2 (por defecto float16 en cuda, int8 en cpu)")
    args = parser.parse_args()

    proyecto = args.proyecto
    audio = args.audio or buscar_audio(proyecto)
    if not audio.exists() and (proyecto / audio).exists():
        audio = proyecto / audio
    if not audio.exists():
        sys.exit(f"No existe el archivo de audio: {audio}")

    salida = args.salida or (proyecto / "trabajo" / "letra.txt")
    if not salida.is_absolute() and not str(salida).startswith(str(proyecto)):
        salida = proyecto / salida

    modelo, dispositivo_real = cargar_modelo(args.modelo, args.dispositivo, args.compute_type)
    print(f"Transcribiendo {audio.name} con faster-whisper ({args.modelo}, {dispositivo_real})...")

    with tempfile.TemporaryDirectory() as tmpdir:
        wav = Path(tmpdir) / "audio_16k.wav"
        a_wav_16k(audio, wav)
        segmentos_iter, info = modelo.transcribe(
            str(wav),
            language=args.idioma,
            word_timestamps=True,
            vad_filter=False,
        )
        lineas_txt: list[str] = []
        segmentos_json: list[dict] = []
        for seg in segmentos_iter:
            texto = seg.text.strip()
            lineas_txt.append(f"{seg.start:7.2f} {seg.end:7.2f}  {texto}")
            palabras = []
            if seg.words:
                tokens = []
                for w in seg.words:
                    palabra = w.word.strip()
                    if not palabra:
                        continue
                    tokens.append(f"{palabra}@{w.start:.2f}")
                    palabras.append(
                        {"word": palabra, "start": round(float(w.start), 3), "end": round(float(w.end), 3)}
                    )
                if tokens:
                    lineas_txt.append("        " + " ".join(tokens))
            segmentos_json.append(
                {"start": round(float(seg.start), 3), "end": round(float(seg.end), 3), "text": texto, "words": palabras}
            )

    escribir_atomico(salida, "\n".join(lineas_txt) + ("\n" if lineas_txt else ""))
    print(f"Idioma detectado: {info.language} ({info.language_probability:.0%}) · {len(segmentos_json)} segmentos")
    print(f"Listo: {salida}")

    if args.salida_json:
        ruta_json = args.salida_json
        if not ruta_json.is_absolute() and not str(ruta_json).startswith(str(proyecto)):
            ruta_json = proyecto / ruta_json
        datos = {
            "audio": str(audio.resolve()),
            "modelo": args.modelo,
            "idioma": info.language,
            "probabilidad_idioma": round(float(info.language_probability), 4),
            "segmentos": segmentos_json,
        }
        escribir_atomico(ruta_json, json.dumps(datos, ensure_ascii=False, indent=2) + "\n")
        print(f"JSON: {ruta_json}")


if __name__ == "__main__":
    main()
