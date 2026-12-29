# /// script
# requires-python = ">=3.12"
# ///
"""Arma el reel: corta clips y fotos al ritmo de la canción y los une con la música.

Uso: uv run tools/assemble.py projects/<proyecto> [--prueba] [--hasta SEG]
                              [--cancion ANALISIS.json] [--montaje LISTA.txt] [--salida VIDEO.mp4]
                              [--workers N] [--nvenc]
     uv run tools/assemble.py projects/<proyecto> --podar [--aplicar]

Necesita `work/song.json` (de beats.py) y `cutlist.txt` en el proyecto (o los indicados con
--cancion y --montaje, útil para probar varias canciones), con una toma por línea:

    archivo  golpes  [desde=SEG] [lento] [girar=90|-90] [llenar|fondo] [sonido[=N]] [ambiente=VOL]
             [tapar=...]  [# nota]

  - archivo: ruta relativa a `originals/` (puede tener espacios).
  - golpes: cuánto dura la toma, en golpes de la canción (16 = una frase); `fin` = hasta que acabe la canción.
    Se cuentan desde el inicio de la primera frase; la primera toma además cubre la entrada de la canción.
  - desde=SEG: segundo del clip donde empieza la toma (por defecto 0).
  - lento: cámara lenta real según los fps del clip (uno de 120 fps va 4 veces más lento).
  - girar=90 / girar=-90: gira el clip 90° en sentido horario / antihorario (para clips grabados de lado).
  - llenar / fondo: fuerza el encuadre. Por defecto los medios verticales llenan el cuadro (recortando
    los bordes) y los horizontales van centrados sobre un fondo desenfocado de sí mismos.
  - sonido / sonido=N: se oye el sonido del clip (motores, voces) y la música baja mientras tanto, durante
    toda la toma o solo sus primeros N golpes; al terminar, la música vuelve a su volumen.
  - ambiente=VOL: se oye de fondo el sonido del clip (olas, viento) a ese volumen (1 = el original), sin
    bajar la música.
  - tapar=ANCHO,ALTO/X,Y: desenfoca un recuadro (placas, caras) de ese tamaño centrado en X,Y, en píxeles del
    archivo original (ya girado). Si lo que hay que tapar se mueve: tapar=ANCHO,ALTO/SEG,X,Y/SEG,X,Y/...
    con el centro en varios segundos del clip; entre uno y otro se mueve en línea recta, y fuera de ese
    intervalo no se tapa nada. Se puede repetir para tapar varias cosas.
Las líneas que empiezan con `#` son comentarios o títulos de sección. Ajustes opcionales, uno por línea:
  - `cancion: work/song_x.json`: qué análisis de canción usar (relativo al proyecto).
  - `contar_desde_golpe: 0`: contar los golpes desde el primero de la canción y no desde la primera
    frase (para cortar también durante la entrada).
  - `fundido_final: SEG`: la última toma se funde a negro en sus últimos SEG segundos, y la música se desvanece.
  - `fin: SEG`: el video termina en ese segundo de la canción (para no dejar el silencio del final).
  - `desde_golpe: N`: el video empieza en el golpe N de la canción (versiones cortas con solo una parte);
    las tomas se cuentan desde ahí.
  - `placas: work/plates.json`: ruta alternativa del archivo centralizado de tapado de placas.

Cada corte cae en el golpe exacto, redondeado al fotograma (30 fps) de forma acumulada, así que no se
acumula desfase. Las tomas se renderizan una a una en `work/clips/` (si no cambian, se reutilizan).
Las zonas guardadas en `work/plates.json` se aplican automáticamente a las tomas que coincidan en
archivo y ventana de tiempo, manteniendo compatibilidad con `tapar=` escrito inline.

Resultado: `exports/<proyecto>_vNN.mp4` con el siguiente número tras el máximo existente (y registrado
en `work/versions.json`), o `work/preview.mp4` con --prueba. --hasta SEG corta el video (y la canción,
con un desvanecido) en ese segundo, para pruebas rápidas. --nvenc acelera borradores con GPU (ignorado en
exportados finales, que siempre usan libx264 -crf 18; cae a CPU si NVENC no está disponible).
--podar lista (dry-run por defecto; con --aplicar borra) tomas huérfanas y `clip_nvenc_*` en `work/clips/`.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path

from media import CacheProbe, consultar_ffprobe, resolver_audio_cancion
from plates import cargar_placas, firma_regla, reglas_para_toma

ANCHO, ALTO, FPS = 1080, 1920, 30
MAX_WORKERS_CPU = min(4, max(1, (os.cpu_count() or 2) // 2))
MAX_WORKERS_NVENC = min(3, os.cpu_count() or 1)
NVENC_PRESET = "p4"
NVENC_CQ = "23"
MUSICA_BAJA = 0.25  # volumen de la música mientras se oye el sonido de un clip
RAMPA = 0.4  # segundos que tarda la música en bajar y en volver
DESENFOQUE = 5  # al tapar, el desenfoque (sigma) es el lado menor del recuadro dividido por esto
FOTOS = {".jpg", ".jpeg", ".png", ".webp"}
LINEA = re.compile(
    r"^(?P<archivo>.+?)\s+(?P<golpes>\d+|fin)"
    r"(?P<opciones>(?:\s+(?:desde=[\d.]+|lento|girar=-?90|llenar|fondo|sonido(?:=\d+)?|ambiente=[\d.]+"
    r"|tapar=\d+,\d+(?:/[\d.]+,[\d.]+(?:,[\d.]+)?)+))*)\s*$"
)


@dataclass
class Tapa:
    ancho: int
    alto: int
    puntos: list[tuple[float | None, float, float]]  # (segundo del clip o None si es fijo, x, y del centro)


@dataclass
class Toma:
    archivo: str
    golpes: int | None  # None = hasta el final
    desde: float = 0.0
    lento: bool = False
    girar: int = 0
    encuadre: str | None = None
    sonido: int = 0  # golpes del inicio de la toma con el sonido del clip (0 = sin sonido)
    ambiente: float = 0.0  # volumen del sonido del clip de fondo (0 = sin sonido)
    tapar: list[Tapa] = field(default_factory=list)
    linea: int = 0


@dataclass
class Sonido:
    origen: Path
    desde: float  # segundo del clip
    inicio: float  # inicio y fin en el video
    fin: float
    volumen: float = 1.0
    baja_musica: bool = True
    entrada: float = 0.05  # segundos del desvanecido al empezar y al terminar
    salida: float = RAMPA


@dataclass
class TomaPlanificada:
    toma: Toma
    golpe_inicio: int
    cuadro_inicio: int
    cuadro_fin: int
    cuadros: int
    inicio: float
    fin: float
    foto: bool


@dataclass
class PlanMontaje:
    inicio_cancion: float
    fin_video: float
    primer_golpe: int
    tomas: list[TomaPlanificada]
    duracion: float
    avisos: list[str]


@dataclass
class TrabajoRender:
    destino: Path
    origen: Path
    es_foto: bool
    desde: float
    cuadros: int
    vf: str
    usar_nvenc: bool = False


def leer_montaje(ruta: Path) -> tuple[list[Toma], dict]:
    tomas, ajustes = [], {}
    for numero, linea in enumerate(ruta.read_text(encoding="utf-8").splitlines(), 1):
        linea = linea.split(" #", 1)[0].strip()
        if not linea or linea.startswith("#"):
            continue
        if re.match(r"^[a-z_]+:", linea):
            clave, valor = (parte.strip() for parte in linea.split(":", 1))
            convertir = {"contar_desde_golpe": int, "desde_golpe": int, "fundido_final": float, "fin": float,
                         "cancion": Path, "placas": Path}.get(clave)
            if not convertir:
                sys.exit(f"{ruta.name}, línea {numero}: no conozco el ajuste '{clave}'")
            ajustes[clave] = convertir(valor)
            continue
        partes = LINEA.match(linea)
        if not partes:
            sys.exit(f"{ruta.name}, línea {numero}: no entiendo '{linea}'")
        toma = Toma(partes["archivo"], None if partes["golpes"] == "fin" else int(partes["golpes"]), linea=numero)
        for opcion in partes["opciones"].split():
            if opcion.startswith("desde="):
                toma.desde = float(opcion[6:])
            elif opcion.startswith("girar="):
                toma.girar = int(opcion[6:])
            elif opcion == "lento":
                toma.lento = True
            elif opcion.startswith("sonido"):
                toma.sonido = int(opcion[7:]) if "=" in opcion else sys.maxsize
            elif opcion.startswith("ambiente="):
                toma.ambiente = float(opcion[9:])
            elif opcion.startswith("tapar="):
                tamano, *puntos = opcion[6:].split("/")
                numeros = [[float(n) for n in p.split(",")] for p in puntos]
                if len(numeros) == 1 and len(numeros[0]) == 2:
                    puntos = [(None, *numeros[0])]
                elif all(len(n) == 3 for n in numeros):
                    puntos = sorted((t, x, y) for t, x, y in numeros)
                else:
                    sys.exit(f"{ruta.name}, línea {numero}: '{opcion}' necesita un centro X,Y o varios SEG,X,Y")
                toma.tapar.append(Tapa(*(int(n) for n in tamano.split(",")), puntos))
            else:
                toma.encuadre = opcion
        tomas.append(toma)
    return tomas, ajustes


def probar(archivo: Path, cache: CacheProbe | None = None) -> dict:
    return cache.probar(archivo) if cache is not None else consultar_ffprobe(archivo)


def tiempo_del_golpe(cancion: dict, i: int) -> float:
    """Instante (en s) del golpe i; después del último, sigue la cuadrícula con el intervalo medio."""
    golpes = cancion["golpes"]
    intervalo = (golpes[-1] - golpes[0]) / (len(golpes) - 1)
    return golpes[i] if i < len(golpes) else golpes[-1] + (i - len(golpes) + 1) * intervalo


def tiempos_de_corte(tomas: list[Toma], cancion: dict, fin_video: float, primer_golpe: int) -> list[float]:
    """Instante (en s) en que termina cada toma, sobre la cuadrícula de golpes de la canción."""
    cortes, indice = [], primer_golpe
    for toma in tomas:
        if toma.golpes is None:
            cortes.append(fin_video)
            break
        indice += toma.golpes
        cortes.append(min(tiempo_del_golpe(cancion, indice), fin_video))
        if cortes[-1] >= fin_video:
            break
    return cortes


def planificar_cortes(
    tomas: list[Toma],
    ajustes: dict,
    cancion: dict,
    hasta: float | None = None,
) -> PlanMontaje:
    """Calcula el inicio, fin y cantidad exacta de cuadros (a FPS) de cada toma sobre la canción.
    Usada tanto por assemble.py como por layers.py para garantizar que los cortes coincidan al fotograma."""
    desde_golpe = ajustes.get("desde_golpe")
    inicio_cancion = tiempo_del_golpe(cancion, desde_golpe) if desde_golpe is not None else 0.0
    fin_video = min(x for x in (cancion["duracion"], ajustes.get("fin"), hasta and inicio_cancion + hasta) if x)
    primer_golpe = desde_golpe if desde_golpe is not None else ajustes.get("contar_desde_golpe", cancion["fase"])
    cortes = tiempos_de_corte(tomas, cancion, fin_video, primer_golpe)
    avisos: list[str] = []
    if len(cortes) < len(tomas):
        avisos.append(
            f"Aviso: la canción se acaba antes: sobran {len(tomas) - len(cortes)} tomas (desde la línea "
            f"{tomas[len(cortes)].linea} de cutlist.txt), no entran."
        )
        tomas_activas = tomas[:len(cortes)]
    else:
        tomas_activas = list(tomas)
    if cortes and cortes[-1] < fin_video:
        avisos.append(
            f"Aviso: las tomas no alcanzan: faltan {fin_video - cortes[-1]:.1f} s de canción; "
            f"se alarga la última toma hasta el final."
        )
        cortes[-1] = fin_video
    cortes_rel = [c - inicio_cancion for c in cortes]  # a segundos del video

    planificadas: list[TomaPlanificada] = []
    anterior_cuadro, golpe = 0, primer_golpe
    for toma, fin_rel in zip(tomas_activas, cortes_rel):
        cuadro_fin = round(fin_rel * FPS)
        cuadros = cuadro_fin - anterior_cuadro
        planificadas.append(
            TomaPlanificada(
                toma=toma,
                golpe_inicio=golpe,
                cuadro_inicio=anterior_cuadro,
                cuadro_fin=cuadro_fin,
                cuadros=cuadros,
                inicio=anterior_cuadro / FPS,
                fin=cuadro_fin / FPS,
                foto=Path(toma.archivo).suffix.lower() in FOTOS,
            )
        )
        anterior_cuadro = cuadro_fin
        golpe += toma.golpes or 0

    return PlanMontaje(
        inicio_cancion=inicio_cancion,
        fin_video=fin_video,
        primer_golpe=primer_golpe,
        tomas=planificadas,
        duracion=anterior_cuadro / FPS,
        avisos=avisos,
    )


def recorrido(tapa: Tapa, eje: int, desde: float, factor_lento: float) -> str:
    """Expresión de FFmpeg con la coordenada (eje 1 = x, 2 = y) del centro de la tapa según el tiempo t de
    la toma: en línea recta entre un punto y el siguiente."""
    if tapa.puntos[0][0] is None:
        return f"{tapa.puntos[0][eje]}"
    claves = [((p[0] - desde) * factor_lento, p[eje]) for p in tapa.puntos]
    expresion = f"{claves[-1][1]}"
    for (t0, v0), (t1, v1) in reversed(list(zip(claves, claves[1:]))):
        expresion = f"if(lt(t,{t1:.3f}),{v0}+({v1 - v0})*(t-{t0:.3f})/{max(t1 - t0, 0.001):.3f},{expresion})"
    return expresion


def desenfoques(toma: Toma, factor_lento: float) -> list[str]:
    """Filtros que desenfocan cada recuadro de `tapar` (sobre el cuadro original, ya girado)."""
    cadena = []
    for k, tapa in enumerate(toma.tapar):
        w, h = tapa.ancho, tapa.alto
        cx, cy = (recorrido(tapa, eje, toma.desde, factor_lento) for eje in (1, 2))
        x, y = f"clip({cx}-{w / 2},0,{{}}-{w})", f"clip({cy}-{h / 2},0,{{}}-{h})"
        cuando = ""
        if tapa.puntos[0][0] is not None:
            inicio, fin = ((tapa.puntos[i][0] - toma.desde) * factor_lento for i in (0, -1))
            cuando = f":enable='between(t,{inicio:.3f},{fin:.3f})'"
        cadena.append(
            f"split[tb{k}][tc{k}];[tc{k}]crop={w}:{h}:'{x.format('iw')}':'{y.format('ih')}',"
            f"gblur=sigma={max(min(w, h) / DESENFOQUE, 2):.1f}[tt{k}];"
            f"[tb{k}][tt{k}]overlay=x='{x.format('W')}':y='{y.format('H')}'{cuando}"
        )
    return cadena


def filtros(toma: Toma, info: dict, cuadros: int, factor_lento: float, fundido: float = 0) -> str:
    cadena = []
    if toma.girar:
        cadena.append("transpose=1" if toma.girar == 90 else "transpose=2")
    if factor_lento != 1:
        cadena.append(f"setpts={factor_lento:.4f}*PTS")
    cadena.append(f"fps={FPS}")
    cadena += desenfoques(toma, factor_lento)
    ancho, alto = (info["alto"], info["ancho"]) if toma.girar else (info["ancho"], info["alto"])
    encuadre = toma.encuadre or ("llenar" if ancho / alto <= 0.75 else "fondo")
    llenar = f"scale={ANCHO}:{ALTO}:force_original_aspect_ratio=increase,crop={ANCHO}:{ALTO}"
    if encuadre == "llenar":
        cadena.append(llenar)
    else:
        cadena.append(
            f"split[a][b];[a]{llenar},scale={ANCHO // 4}:{ALTO // 4},boxblur=12:2,"
            f"scale={ANCHO}:{ALTO},eq=brightness=-0.08[fondo];"
            f"[b]scale={ANCHO}:{ALTO}:force_original_aspect_ratio=decrease[frente];"
            f"[fondo][frente]overlay=(W-w)/2:(H-h)/2"
        )
    cadena.append(f"tpad=stop_mode=clone:stop={cuadros}")
    if fundido:
        cadena.append(f"fade=t=out:st={max(cuadros / FPS - fundido, 0):.3f}:d={fundido}")
    cadena.append("setsar=1,format=yuv420p")
    return ",".join(cadena)


def tiene_audio(archivo: Path, cache: CacheProbe | None = None) -> bool:
    return bool(probar(archivo, cache=cache)["tiene_audio"])


def nvenc_disponible() -> bool:
    """Comprueba con una codificación mínima (256x256) si h264_nvenc está disponible y funciona."""
    try:
        resultado = subprocess.run(
            [
                "ffmpeg", "-v", "error", "-f", "lavfi",
                "-i", "color=c=black:s=256x256:d=0.05:r=30",
                "-c:v", "h264_nvenc", "-preset", NVENC_PRESET, "-cq", NVENC_CQ,
                "-pix_fmt", "yuv420p", "-f", "null", "-",
            ],
            capture_output=True,
            timeout=15,
        )
        return resultado.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def audio_mezclado(sonidos: list[Sonido], duracion: float, desvanecer: float = 0) -> tuple[list[str], str]:
    """Entradas y filtro para la música (entrada 1) con el sonido de algunos clips encima. Mientras suena
    un clip con `baja_musica`, la música baja."""
    entradas, cadenas, rampas = [], [], []
    for k, s in enumerate(sonidos, 2):
        dura = s.fin - s.inicio
        entradas += ["-ss", f"{s.desde:.3f}", "-t", f"{dura:.3f}", "-i", str(s.origen)]
        cadenas.append(f"[{k}:a]volume={s.volumen},afade=t=in:d={s.entrada},"
                       f"afade=t=out:st={max(dura - s.salida, 0):.3f}:d={s.salida},"
                       f"adelay={round(s.inicio * 1000)}:all=1[s{k}]")
        if s.baja_musica:
            rampas.append(f"clip((t-{s.inicio:.3f})/{RAMPA},0,1)*clip(({s.fin:.3f}-t)/{RAMPA},0,1)")
    musica = "[1:a]anull"
    if rampas:
        musica = f"[1:a]volume=eval=frame:volume='1-{1 - MUSICA_BAJA}*min(1,{'+'.join(rampas)})'"
    if sonidos:
        etiquetas = "".join(f"[s{k}]" for k in range(2, len(sonidos) + 2))
        musica += f"[m];[m]{etiquetas}amix=inputs={len(sonidos) + 1}:normalize=0:duration=first"
    if desvanecer:
        musica += f",afade=t=out:st={max(duracion - desvanecer, 0):.3f}:d={desvanecer}"
    return entradas, ";".join([*cadenas, musica + "[a]"])


def _tapas_de_toma(
    toma: Toma,
    cuadros: int,
    es_foto: bool,
    factor_lento: float,
    placas_proyecto: dict[str, list[dict]] | None = None,
) -> list[Tapa]:
    """Combina los `tapar=` inline de la toma con las reglas centralizadas de `work/plates.json`
    que solapan su ventana temporal, evitando duplicados exactos."""
    combinadas = list(toma.tapar)
    if not placas_proyecto:
        return combinadas
    hasta_clip = None if es_foto else toma.desde + (cuadros / FPS) / max(factor_lento, 1e-6)
    vistos = {firma_regla(t.ancho, t.alto, t.puntos) for t in combinadas}
    for regla in reglas_para_toma(placas_proyecto, toma.archivo, toma.desde, hasta_clip):
        puntos = [(None if p[0] is None else float(p[0]), float(p[1]), float(p[2])) for p in regla["puntos"]]
        f = firma_regla(regla["ancho"], regla["alto"], puntos)
        if f not in vistos:
            combinadas.append(Tapa(int(regla["ancho"]), int(regla["alto"]), puntos))
            vistos.add(f)
    return combinadas


def clave_origen_relativa(origen: Path, proyecto: Path | None = None) -> str:
    """Ruta POSIX normalizada relativa al proyecto para que el hash SHA-1 no dependa del CWD."""
    resuelta = origen.resolve()
    if proyecto is not None:
        try:
            return resuelta.relative_to(proyecto.resolve()).as_posix()
        except ValueError:
            pass
    return resuelta.as_posix()


def preparar_render(
    toma: Toma,
    origen: Path,
    cuadros: int,
    carpeta: Path,
    fundido: float = 0,
    cache: CacheProbe | None = None,
    usar_nvenc: bool = False,
    proyecto: Path | None = None,
    placas_proyecto: dict[str, list[dict]] | None = None,
    migrar_legado: bool = True,
) -> tuple[TrabajoRender, list[str]]:
    avisos = []
    es_foto = origen.suffix.lower() in FOTOS
    info = probar(origen, cache=cache)
    factor_lento = 1.0
    if toma.lento and not es_foto:
        factor_lento = info["fps"] / FPS
        if factor_lento < 1.5:
            avisos.append(f"pide 'lento' pero el clip es de {info['fps']:.0f} fps: no hay cámara lenta real")
            factor_lento = 1.0
    if not es_foto:
        disponible = (info["duracion"] - toma.desde) * factor_lento
        if disponible < cuadros / FPS:
            avisos.append(f"el clip solo da {max(disponible, 0):.2f} s desde {toma.desde} s y la toma dura "
                          f"{cuadros / FPS:.2f} s: se congela el último cuadro")

    tapas = _tapas_de_toma(toma, cuadros, es_foto, factor_lento, placas_proyecto)
    toma_efectiva = Toma(
        archivo=toma.archivo,
        golpes=toma.golpes,
        desde=toma.desde,
        lento=toma.lento,
        girar=toma.girar,
        encuadre=toma.encuadre,
        sonido=toma.sonido,
        ambiente=toma.ambiente,
        tapar=tapas,
        linea=toma.linea,
    )
    vf = filtros(toma_efectiva, info, cuadros, factor_lento, fundido)
    st = origen.stat()
    clave_rel = clave_origen_relativa(origen, proyecto)
    base_canonica = f"{clave_rel}|{st.st_mtime}|{cuadros}|{toma.desde}|{vf}"
    if usar_nvenc:
        clave = hashlib.sha1(f"{base_canonica}|nvenc:{NVENC_PRESET}:{NVENC_CQ}".encode()).hexdigest()[:12]
        destino = carpeta / f"clip_nvenc_{clave}.mp4"
    else:
        clave = hashlib.sha1(base_canonica.encode()).hexdigest()[:12]
        destino = carpeta / f"clip_{clave}.mp4"
        if migrar_legado and not destino.exists():
            # Compatibilidad transparente: si existe una toma con el hash anterior (ruta no normalizada o prefijo legado),
            # la promovemos al nombre canónico para no recodificar clips ya cacheados.
            base_legada = f"{origen}|{st.st_mtime}|{cuadros}|{toma.desde}|{vf}"
            clave_legada = hashlib.sha1(base_legada.encode()).hexdigest()[:12]
            for legado in (carpeta / f"toma_{clave}.mp4", carpeta / f"toma_{clave_legada}.mp4"):
                if legado.exists() and legado != destino:
                    try:
                        os.replace(legado, destino)
                        break
                    except OSError:
                        pass
    return TrabajoRender(destino, origen, es_foto, toma.desde, cuadros, vf, usar_nvenc), avisos


def ejecutar_render(trabajo: TrabajoRender) -> Path:
    if trabajo.destino.exists():
        return trabajo.destino
    entrada = (
        ["-loop", "1", "-framerate", str(FPS), "-i", str(trabajo.origen)]
        if trabajo.es_foto
        else ["-ss", f"{trabajo.desde:.3f}", "-i", str(trabajo.origen)]
    )
    codec = (
        ["-c:v", "h264_nvenc", "-preset", NVENC_PRESET, "-cq", NVENC_CQ]
        if trabajo.usar_nvenc
        else ["-c:v", "libx264", "-preset", "medium", "-crf", "18"]
    )
    tmp = trabajo.destino.with_name(f".{trabajo.destino.stem}.{os.getpid()}.{threading.get_ident()}.tmp.mp4")
    try:
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", *entrada, "-filter_complex", f"[0:v]{trabajo.vf}[v]", "-map", "[v]",
             "-frames:v", str(trabajo.cuadros), "-r", str(FPS), "-an", *codec,
             "-pix_fmt", "yuv420p", "-video_track_timescale", "15360", str(tmp)],
            check=True,
        )
        os.replace(tmp, trabajo.destino)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return trabajo.destino


def renderizar(
    toma: Toma,
    origen: Path,
    cuadros: int,
    carpeta: Path,
    fundido: float = 0,
    cache: CacheProbe | None = None,
    usar_nvenc: bool = False,
    proyecto: Path | None = None,
    placas_proyecto: dict[str, list[dict]] | None = None,
) -> tuple[Path, list[str]]:
    trabajo, avisos = preparar_render(
        toma, origen, cuadros, carpeta, fundido, cache=cache, usar_nvenc=usar_nvenc,
        proyecto=proyecto, placas_proyecto=placas_proyecto,
    )
    ejecutar_render(trabajo)
    return trabajo.destino, avisos


def _ruta_registro_versiones(exportados: Path) -> Path | None:
    proyecto = exportados.parent
    if exportados.name == "exports" or (proyecto / "work").exists():
        return proyecto / "work" / "versions.json"
    return None


def _leer_registro_versiones(ruta: Path) -> dict[str, int]:
    if not ruta.exists():
        return {}
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if isinstance(datos, dict) and isinstance(datos.get("ultimo"), dict):
        return {str(k): int(v) for k, v in datos["ultimo"].items() if isinstance(v, int)}
    return {}


def registrar_version(salida: Path) -> None:
    """Persiste en `work/versions.json` el mayor vNN exportado para evitar reutilizarlo tras renombrar."""
    coincidencia = re.fullmatch(r"(.+)_v(\d+)\.mp4", salida.name)
    if not coincidencia:
        return
    registro = _ruta_registro_versiones(salida.parent)
    if registro is None:
        return
    nombre, numero = coincidencia.group(1), int(coincidencia.group(2))
    actual = _leer_registro_versiones(registro)
    if actual.get(nombre, 0) >= numero:
        return
    actual[nombre] = numero
    registro.parent.mkdir(parents=True, exist_ok=True)
    contenido = json.dumps({"version": 1, "ultimo": dict(sorted(actual.items()))}, ensure_ascii=False, indent=2)
    tmp = registro.with_name(f".{registro.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_text(contenido + "\n", encoding="utf-8")
        os.replace(tmp, registro)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def siguiente_version(exportados: Path, nombre: str) -> Path:
    patron = re.compile(rf"^{re.escape(nombre)}_v(\d+)\.mp4$")
    mayor = 0
    if exportados.exists():
        for archivo in exportados.iterdir():
            if archivo.is_file() and (coincidencia := patron.match(archivo.name)):
                mayor = max(mayor, int(coincidencia.group(1)))

    registro = _ruta_registro_versiones(exportados)
    if registro is not None:
        mayor = max(mayor, _leer_registro_versiones(registro).get(nombre, 0))

    notas = exportados.parent / "notes.md"
    if exportados.name == "exports" and notas.exists():
        try:
            texto = notas.read_text(encoding="utf-8")
            for m in re.findall(rf"\b{re.escape(nombre)}_v(\d+)\.mp4\b", texto):
                mayor = max(mayor, int(m))
        except OSError:
            pass

    return exportados / f"{nombre}_v{mayor + 1:02d}.mp4"


def podar_tomas(proyecto: Path, aplicar: bool = False) -> tuple[list[Path], list[Path], list[Path]]:
    """Identifica (y borra solo si `aplicar=True`) tomas huérfanas, `clip_nvenc_*` y `.tmp.mp4`
    en `work/clips/`, protegiendo las tomas activas de todos los `cutlist*.txt` del proyecto."""
    carpeta = proyecto / "work" / "clips"
    if not carpeta.exists():
        print(f"No existe {carpeta}: nada que podar.")
        return [], [], []

    montajes = sorted(p for p in proyecto.glob("cutlist*.txt") if p.is_file())
    if not montajes:
        sys.exit(f"No se encontró ningún cutlist*.txt en {proyecto}; se cancela --podar por seguridad.")

    activas: set[Path] = set()
    originales = proyecto / "originals"
    with CacheProbe(proyecto) as cache:
        for ruta_montaje in montajes:
            tomas, ajustes = leer_montaje(ruta_montaje)
            ruta_cancion = proyecto / ajustes["cancion"] if "cancion" in ajustes else proyecto / "work" / "song.json"
            if not ruta_cancion.exists():
                sys.exit(f"Falta {ruta_cancion} referido por {ruta_montaje.name}; se cancela --podar por seguridad.")
            cancion = json.loads(ruta_cancion.read_text(encoding="utf-8"))
            placas_proyecto = cargar_placas(proyecto, ajustes.get("placas"))
            plan = planificar_cortes(tomas, ajustes, cancion)
            for n, tp in enumerate(plan.tomas, 1):
                origen = originales / tp.toma.archivo
                if not origen.exists():
                    sys.exit(f"Falta {origen} referido por {ruta_montaje.name}; se cancela --podar por seguridad.")
                fundido = ajustes.get("fundido_final", 0) if n == len(plan.tomas) else 0
                tr, _ = preparar_render(
                    tp.toma, origen, tp.cuadros, carpeta, fundido, cache=cache, usar_nvenc=False,
                    proyecto=proyecto, placas_proyecto=placas_proyecto, migrar_legado=False,
                )
                activas.add(tr.destino.resolve())
                # Proteger también la variante legada (ruta relativa sin normalizar o prefijo toma_) si aún no se migró.
                base_legada = f"{origen}|{origen.stat().st_mtime}|{tp.cuadros}|{tp.toma.desde}|{tr.vf}"
                legado = carpeta / f"toma_{hashlib.sha1(base_legada.encode()).hexdigest()[:12]}.mp4"
                activas.add(legado.resolve())

    huerfanas, nvenc, temporales = [], [], []
    for archivo in sorted(carpeta.iterdir()):
        if not archivo.is_file():
            continue
        nombre = archivo.name
        if nombre.endswith(".tmp.mp4"):
            temporales.append(archivo)
        elif nombre.startswith(("clip_nvenc_", "toma_nvenc_")) and nombre.endswith(".mp4"):
            nvenc.append(archivo)
        elif nombre.startswith(("clip_", "toma_")) and nombre.endswith(".mp4"):
            if archivo.resolve() not in activas:
                huerfanas.append(archivo)

    todos = [*huerfanas, *nvenc, *temporales]
    bytes_total = sum(a.stat().st_size for a in todos)
    mb = bytes_total / (1024 * 1024)
    modo = "APLICADO" if aplicar else "DRY-RUN (sin borrar; usa --aplicar para eliminar)"
    print(f"Podado de {carpeta} [{modo}]")
    print(f"  Montajes protegidos: {', '.join(m.name for m in montajes)}")
    print(f"  Tomas huérfanas: {len(huerfanas)} · Borradores NVENC: {len(nvenc)} · Temporales: {len(temporales)}")
    print(f"  Espacio total: {mb:.2f} MB ({len(todos)} archivo(s))")
    for archivo in todos[:15]:
        print(f"    - {archivo.name} ({archivo.stat().st_size / 1024:.0f} KB)")
    if len(todos) > 15:
        print(f"    ... y {len(todos) - 15} más")

    if aplicar:
        for archivo in todos:
            archivo.unlink(missing_ok=True)
        print(f"Listo: {len(todos)} archivo(s) eliminado(s) ({mb:.2f} MB liberados).")
    return huerfanas, nvenc, temporales


def m_ss(segundos: float) -> str:
    return f"{int(segundos // 60)}:{segundos % 60:05.2f}"


def main() -> None:
    parser = argparse.ArgumentParser(description="Arma el reel al ritmo de la canción.")
    parser.add_argument("proyecto", type=Path)
    parser.add_argument("--prueba", action="store_true", help="guardar en work/preview.mp4")
    parser.add_argument("--hasta", type=float, help="cortar el video en este segundo")
    parser.add_argument("--cancion", type=Path, help="análisis de la canción (por defecto work/song.json)")
    parser.add_argument("--montaje", type=Path, help="lista de tomas (por defecto cutlist.txt del proyecto)")
    parser.add_argument("--salida", type=Path, help="archivo de video resultante")
    parser.add_argument("--workers", type=int, help="hilos en paralelo para renderizar tomas")
    parser.add_argument("--nvenc", action="store_true",
                        help="usar h264_nvenc en borradores (ignorado en exportados finales; cae a CPU si no hay NVENC)")
    parser.add_argument("--podar", action="store_true",
                        help="listar tomas huérfanas y clip_nvenc_* en work/clips/ (dry-run por defecto)")
    parser.add_argument("--aplicar", action="store_true",
                        help="junto con --podar, elimina los archivos listados en work/clips/")
    args = parser.parse_args()
    proyecto, prueba, hasta = args.proyecto, args.prueba, args.hasta
    if args.podar:
        podar_tomas(proyecto, aplicar=args.aplicar)
        return
    if args.aplicar:
        sys.exit("--aplicar solo se usa junto con --podar.")
    originales, trabajo = proyecto / "originals", proyecto / "work"
    montaje = args.montaje or proyecto / "cutlist.txt"
    tomas, ajustes = leer_montaje(montaje)
    placas_proyecto = cargar_placas(proyecto, ajustes.get("placas"))
    ruta_cancion = args.cancion or (proyecto / ajustes["cancion"] if "cancion" in ajustes else trabajo / "song.json")
    cancion = json.loads(ruta_cancion.read_text(encoding="utf-8"))
    for toma in tomas:
        if not (originales / toma.archivo).exists():
            sys.exit(f"{montaje.name}, línea {toma.linea}: no existe originals/{toma.archivo}")

    if args.salida:
        salida = args.salida
    elif prueba:
        salida = trabajo / "preview.mp4"
    else:
        salida = siguiente_version(proyecto / "exports", proyecto.name)

    exportados_dir = (proyecto / "exports").resolve()
    es_exportado_final = not prueba and (
        args.salida is None or exportados_dir in salida.resolve().parents
    )
    usar_nvenc = False
    if args.nvenc:
        if es_exportado_final:
            print("Aviso: --nvenc es solo para borradores; los exportados finales siempre usan libx264 -crf 18.")
        elif nvenc_disponible():
            usar_nvenc = True
            print(f"Modo borrador rápido: h264_nvenc (preset {NVENC_PRESET}, cq {NVENC_CQ}).")
        else:
            print("Aviso: h264_nvenc no está disponible; se usa libx264 en CPU.")

    limite_workers = 4 if usar_nvenc else 8
    por_defecto = MAX_WORKERS_NVENC if usar_nvenc else MAX_WORKERS_CPU
    workers = max(1, min(args.workers if args.workers is not None else por_defecto, limite_workers))

    plan = planificar_cortes(tomas, ajustes, cancion, hasta=hasta)
    for aviso in plan.avisos:
        print(aviso)

    carpeta = trabajo / "clips"
    carpeta.mkdir(parents=True, exist_ok=True)
    lista, sonidos, pendientes = [], [], {}

    with CacheProbe(proyecto) as cache:
        if workers > 1:
            unicos = list(dict.fromkeys(originales / tp.toma.archivo for tp in plan.tomas))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                list(pool.map(cache.probar, unicos))

        print(" #  Inicio    Dura   Golpes  Archivo")
        for n, tp in enumerate(plan.tomas, 1):
            toma = tp.toma
            golpes = "fin" if toma.golpes is None else toma.golpes
            fundido = ajustes.get("fundido_final", 0) if n == len(plan.tomas) else 0
            origen = originales / toma.archivo
            trabajo_render, avisos = preparar_render(
                toma, origen, tp.cuadros, carpeta, fundido, cache=cache, usar_nvenc=usar_nvenc,
                proyecto=proyecto, placas_proyecto=placas_proyecto,
            )
            info_t = probar(origen, cache=cache)
            factor_t = (info_t["fps"] / FPS) if (toma.lento and not tp.foto and info_t["fps"] / FPS >= 1.5) else 1.0
            n_tapas = len(_tapas_de_toma(toma, tp.cuadros, tp.foto, factor_t, placas_proyecto))
            extras = " ".join(e for e in [toma.desde and f"desde={toma.desde}", toma.lento and "lento",
                                          toma.girar and f"girar={toma.girar}", toma.encuadre,
                                          n_tapas and f"tapar×{n_tapas}"] if e)
            print(f"{n:2d}  {m_ss(tp.inicio)}  {tp.cuadros / FPS:5.2f}s  {golpes:>5}   {toma.archivo} {extras}")
            for aviso in avisos:
                print(f"      Aviso: {aviso}")
            lista.append(trabajo_render.destino)
            if not trabajo_render.destino.exists():
                pendientes.setdefault(trabajo_render.destino, trabajo_render)
            if toma.sonido or toma.ambiente:
                if toma.lento or tp.foto or not tiene_audio(origen, cache=cache):
                    print("      Aviso: 'sonido' y 'ambiente' solo sirven en clips con audio y sin 'lento': se ignoran")
                elif toma.sonido:
                    fin_sonido = min(
                        tp.fin,
                        tiempo_del_golpe(cancion, tp.golpe_inicio + toma.sonido) - plan.inicio_cancion,
                    )
                    sonidos.append(Sonido(origen, toma.desde, tp.inicio, fin_sonido, salida=max(RAMPA, fundido)))
                    print(f"      Sonido del clip hasta {m_ss(fin_sonido)}, con la música baja")
                else:
                    sonidos.append(Sonido(origen, toma.desde, tp.inicio, tp.fin, toma.ambiente,
                                          baja_musica=False, entrada=RAMPA, salida=max(RAMPA, fundido)))
                    print(f"      Sonido del clip de fondo, al {toma.ambiente:.0%}")

    if pendientes:
        trabajos = list(pendientes.values())
        total_pend = len(trabajos)
        if workers == 1 or total_pend == 1:
            for i, tr in enumerate(trabajos, 1):
                print(f"\rRenderizando tomas: {i}/{total_pend} ({tr.origen.name})".ljust(76), end="", flush=True)
                ejecutar_render(tr)
        else:
            lock_impresion = threading.Lock()
            hechos = 0

            def _render(tr: TrabajoRender) -> None:
                nonlocal hechos
                ejecutar_render(tr)
                with lock_impresion:
                    hechos += 1
                    print(f"\rRenderizando tomas ({workers} hilos): {hechos}/{total_pend}".ljust(76), end="", flush=True)

            with ThreadPoolExecutor(max_workers=workers) as pool:
                list(pool.map(_render, trabajos))
        print()

    lista_txt = carpeta / "list.txt"
    lista_txt.write_text("".join(f"file '{p.resolve().as_posix()}'\n" for p in lista), encoding="utf-8")
    salida.parent.mkdir(parents=True, exist_ok=True)
    duracion = plan.duracion
    # El audio se desvanece al final: con --hasta (pruebas) y con el fundido final (por si la canción no ha terminado)
    entradas, filtro_audio = audio_mezclado(sonidos, duracion, 1.5 if hasta else ajustes.get("fundido_final", 0))
    audio_cancion = resolver_audio_cancion(proyecto, cancion["cancion"])
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lista_txt),
         "-ss", f"{plan.inicio_cancion:.3f}", "-i", str(audio_cancion), *entradas, "-filter_complex", filtro_audio,
         "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-t", f"{duracion:.3f}",
         "-movflags", "+faststart", str(salida)],
        check=True,
    )
    registrar_version(salida)
    print(f"\nListo: {salida} ({m_ss(duracion)}, {len(lista)} tomas)")


if __name__ == "__main__":
    main()
