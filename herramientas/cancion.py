# /// script
# requires-python = ">=3.12"
# dependencies = ["librosa", "numpy"]
# ///
"""Analiza la canción de un proyecto: golpes, frases y partes con más o menos energía.

Uso: uv run herramientas/cancion.py proyectos/<proyecto> [ruta_cancion] [--fase N] [--salida ARCHIVO.json]

Sin ruta, usa el único archivo de audio de `musica/`. Con varias canciones en prueba, usar
`--salida` para guardar cada análisis por separado (p. ej. `trabajo/cancion_home.json`).
Las frases son bloques de 16 golpes. El análisis elige solo dónde empieza la primera
(la "fase", entre los golpes 0 y 15), buscando los golpes donde la música cambia o
acentúa. Con `--fase N` se fuerza a mano si el oído dice otra cosa.

Resultado: `trabajo/cancion.json` (lo usa montar.py) y un resumen en pantalla.
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

import librosa
import numpy as np
from scipy.ndimage import median_filter

from medios import ruta_relativa_proyecto

AUDIO = {".mp3", ".m4a", ".wav", ".flac", ".aac", ".ogg", ".opus", ".mp4", ".webm"}
GOLPES_POR_FRASE = 16
MUESTREO = 22050
SALTO = 512


def m_ss(segundos: float) -> str:
    return f"{int(segundos // 60)}:{segundos % 60:05.2f}"


def buscar_cancion(proyecto: Path) -> Path:
    candidatas = [a for a in (proyecto / "musica").iterdir() if a.suffix.lower() in AUDIO]
    if len(candidatas) != 1:
        sys.exit(f"Esperaba un solo archivo de audio en {proyecto / 'musica'} y hay {len(candidatas)}: indica la ruta.")
    return candidatas[0]


def a_wav(cancion: Path, destino: Path) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(cancion), "-vn", "-ac", "1",
                    "-ar", str(MUESTREO), str(destino)], check=True)


def novedad(por_golpe: np.ndarray, ventana: int) -> np.ndarray:
    """Diferencia entre los `ventana` golpes que siguen y los que preceden a cada golpe (en desviaciones típicas)."""
    n = por_golpe.shape[1]
    resultado = np.zeros(n)
    for i in range(ventana, n - ventana):
        resultado[i] = np.linalg.norm(por_golpe[:, i:i + ventana].mean(1) - por_golpe[:, i - ventana:i].mean(1))
    return (resultado - resultado.mean()) / (resultado.std() + 1e-9)


def cambio_por_golpe(y: np.ndarray, sr: int, cuadros_golpe: np.ndarray) -> np.ndarray:
    """Cuánto cambia el sonido en cada golpe. Una frase nueva suele cambiar el timbre (entra o sale un
    instrumento); el acento del golpe no sirve: en la canción de referencia marcaba la mitad de la frase."""
    mfcc = librosa.util.normalize(librosa.feature.mfcc(y=y, sr=sr, hop_length=SALTO, n_mfcc=13), axis=1)
    croma = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=SALTO)
    timbre = librosa.util.sync(mfcc, cuadros_golpe, aggregate=np.mean)[:, 1:]
    todo = librosa.util.sync(np.vstack([mfcc, croma]), cuadros_golpe, aggregate=np.mean)[:, 1:]
    return novedad(timbre, 4) + novedad(todo, 8)


def seguir_golpes(onset: np.ndarray, sr: int, fin_musica: float) -> tuple[np.ndarray, bool]:
    """Golpes de la canción. Primero con tempo fijo; si se pierden antes de que acabe la música
    (la canción acelera o frena), se repite siguiendo el tempo local y sin descartar los golpes
    finales (librosa los recorta como "débiles" cuando el tempo ya no encaja)."""
    tempo, cuadros = librosa.beat.beat_track(onset_envelope=onset, sr=sr, hop_length=SALTO)
    ultimo = librosa.frames_to_time(cuadros[-1], sr=sr, hop_length=SALTO)
    if ultimo >= fin_musica - 4 * 60 / float(np.atleast_1d(tempo)[0]):
        return cuadros, False
    local = librosa.feature.tempo(onset_envelope=onset, sr=sr, hop_length=SALTO, aggregate=None)
    local = median_filter(local, size=int(10 * sr / SALTO))  # suaviza el tempo en ventanas de ~10 s
    _, cuadros = librosa.beat.beat_track(onset_envelope=onset, sr=sr, hop_length=SALTO, bpm=local, trim=False)
    return cuadros, True


def nivel(energia: float) -> str:
    return "tranquila" if energia < 0.55 else "media" if energia < 0.8 else "fuerte"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # para que "≈" no falle si la salida va a un archivo en Windows
    parser = argparse.ArgumentParser(description="Analiza la canción de un proyecto.")
    parser.add_argument("proyecto", type=Path)
    parser.add_argument("cancion", type=Path, nargs="?")
    parser.add_argument("--fase", type=int)
    parser.add_argument("--salida", type=Path)
    args = parser.parse_args()
    proyecto = args.proyecto
    fase_forzada = args.fase
    cancion = args.cancion or buscar_cancion(proyecto)
    trabajo = proyecto / "trabajo"
    trabajo.mkdir(parents=True, exist_ok=True)
    salida = args.salida or trabajo / "cancion.json"
    wav = salida.with_suffix(".wav")
    a_wav(cancion, wav)

    y, sr = librosa.load(wav, sr=MUESTREO, mono=True)
    duracion = len(y) / sr
    rms = librosa.feature.rms(y=y, hop_length=SALTO)[0]
    tiempos_rms = librosa.times_like(rms, sr=sr, hop_length=SALTO)
    onset = librosa.onset.onset_strength(y=y, sr=sr, hop_length=SALTO)
    cuadros_golpe, tempo_variable = seguir_golpes(onset, sr, float(tiempos_rms[rms > 0.1 * rms.max()][-1]))
    golpes = librosa.frames_to_time(cuadros_golpe, sr=sr, hop_length=SALTO)

    cambio = cambio_por_golpe(y, sr, cuadros_golpe)
    puntaje_fase = np.array([cambio[f::GOLPES_POR_FRASE].mean() for f in range(GOLPES_POR_FRASE)])
    candidatas = [int(f) for f in np.argsort(-puntaje_fase)[:2]]
    fase = fase_forzada if fase_forzada is not None else candidatas[0]
    inicios = list(range(fase, len(golpes), GOLPES_POR_FRASE))
    frases = []
    for n, g in enumerate(inicios):
        inicio = float(golpes[g])
        fin = float(golpes[g + GOLPES_POR_FRASE]) if g + GOLPES_POR_FRASE < len(golpes) else duracion
        tramo = rms[(tiempos_rms >= inicio) & (tiempos_rms < fin)]
        frases.append({"n": n + 1, "golpe": g, "inicio": round(inicio, 3), "fin": round(fin, 3),
                       "energia": float(tramo.mean()) if len(tramo) else 0.0,
                       "cambio": round(float(cambio[g]), 3)})
    maxima = max(f["energia"] for f in frases)
    for f in frases:
        f["energia"] = round(f["energia"] / maxima, 2)
        f["nivel"] = nivel(f["energia"])

    secciones = []
    for f in frases:
        if secciones and secciones[-1]["nivel"] == f["nivel"]:
            secciones[-1]["fin"] = f["fin"]
            secciones[-1]["frases"][1] = f["n"]
        else:
            secciones.append({"nivel": f["nivel"], "inicio": f["inicio"], "fin": f["fin"], "frases": [f["n"], f["n"]]})

    intervalos = np.diff(golpes)
    bpm = 60 / float(np.median(intervalos))
    bpm_inicio, bpm_final = 60 / float(np.median(intervalos[:32])), 60 / float(np.median(intervalos[-32:]))
    datos = {
        "cancion": ruta_relativa_proyecto(cancion, proyecto),
        "duracion": round(duracion, 3),
        "bpm": round(bpm, 2),
        "tempo_variable": tempo_variable,
        "golpes_por_frase": GOLPES_POR_FRASE,
        "fase": fase,
        "fases_candidatas": candidatas,
        "golpes": [round(float(g), 3) for g in golpes],
        "frases": frases,
        "secciones": secciones,
    }
    salida.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"{cancion.name}: {m_ss(duracion)}, {bpm:.0f} BPM ({60 / bpm:.3f} s por golpe, "
          f"una frase de {GOLPES_POR_FRASE} golpes ≈ {GOLPES_POR_FRASE * 60 / bpm:.1f} s)")
    if tempo_variable:
        print(f"El tempo cambia: empieza a {bpm_inicio:.0f} BPM y termina a {bpm_final:.0f} BPM.")
    origen = "forzada" if fase_forzada is not None else "detectada"
    print(f"Primera frase en el golpe {fase} ({m_ss(golpes[fase])}), fase {origen}; "
          f"lo anterior es la entrada de la canción.")
    print(f"Fases candidatas: {candidatas[0]} (puntaje {puntaje_fase[candidatas[0]]:.2f}), "
          f"{candidatas[1]} ({puntaje_fase[candidatas[1]]:.2f}). Si las frases suenan corridas, usar --fase.\n")
    print("Frase  Inicio    Energía")
    for f in frases:
        barra = "█" * round(f["energia"] * 20)
        print(f"{f['n']:5d}  {m_ss(f['inicio'])}  {f['energia']:.2f} {barra:<20} {f['nivel']}")
    print("\nPartes:")
    for s in secciones:
        print(f"  {m_ss(s['inicio'])}–{m_ss(s['fin'])}  {s['nivel']:<9} (frases {s['frases'][0]}–{s['frases'][1]})")
    print(f"\nGuardado en {salida}")


if __name__ == "__main__":
    main()
