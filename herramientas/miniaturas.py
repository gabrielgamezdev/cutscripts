# /// script
# requires-python = ">=3.12"
# ///
"""Genera una página con miniaturas de todos los clips y fotos de un proyecto.

Uso: uv run herramientas/miniaturas.py proyectos/<proyecto> [--workers N]

Si el proyecto tiene `orden.txt`, la página sigue ese orden:
  - una línea por archivo (ruta relativa a `originales/`), con una nota opcional: `clip.mp4  # llegada a la playa`
  - `# Título` empieza una sección
Lo que no esté en la lista va al final, en "Sin ubicar".
Cada tarjeta lleva un número correlativo, salvo los archivos que ya traen un nombre corto propio (una
letra y un número, como B1 o B11): esos muestran su nombre y no consumen número, así que agregar material
nuevo no cambia los números que el usuario ya conoce.

Resultado: `trabajo/miniaturas.html` (las imágenes quedan en `trabajo/miniaturas/`).
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import html
import os
import re
import subprocess
import sys
import threading
from pathlib import Path
from urllib.parse import quote

from medios import CacheProbe, consultar_ffprobe

VIDEOS = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".mts"}
FOTOS = {".jpg", ".jpeg", ".png", ".webp"}
ALTO = 320  # alto de cada miniatura, en píxeles
POSICIONES = (0.15, 0.5, 0.85)  # en qué parte de cada clip se toma un fotograma
MAX_WORKERS = min(4, os.cpu_count() or 1)


def probar(archivo: Path, cache: CacheProbe | None = None) -> dict:
    info = cache.probar(archivo) if cache is not None else consultar_ffprobe(archivo)
    return {**info, "fps": round(info["fps"])}


def fotograma(origen: Path, destino: Path, segundo: float | None = None) -> None:
    if destino.exists():
        return
    tmp = destino.with_name(f".{destino.stem}.{os.getpid()}.{threading.get_ident()}.tmp{destino.suffix}")
    comando = ["ffmpeg", "-v", "error", "-y"]
    if segundo is not None:
        comando += ["-ss", f"{segundo:.2f}"]
    comando += ["-i", str(origen), "-frames:v", "1", "-vf", f"scale=-2:{ALTO}", "-q:v", "4", str(tmp)]
    try:
        subprocess.run(comando, check=True)
        os.replace(tmp, destino)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def leer_orden(orden: Path, archivos: dict[str, Path]) -> list[tuple[str, list[tuple[str, str]]]]:
    """Agrupa los archivos en secciones según orden.txt: [(título, [(nombre, nota)])]."""
    pendientes = dict(archivos)
    secciones: list[tuple[str, list[tuple[str, str]]]] = []
    if orden.exists():
        for linea in orden.read_text(encoding="utf-8").splitlines():
            linea = linea.strip()
            if not linea:
                continue
            if linea.startswith("#"):
                secciones.append((linea.lstrip("# "), []))
                continue
            nombre, _, nota = (parte.strip() for parte in linea.partition("#"))
            if nombre not in pendientes:
                print(f"Aviso: '{nombre}' de orden.txt no está en originales/ (o está repetido)")
                continue
            if not secciones:
                secciones.append(("", []))
            secciones[-1][1].append((nombre, nota))
            del pendientes[nombre]
    if pendientes:
        secciones.append(("Sin ubicar" if secciones else "", [(n, "") for n in pendientes]))
    return secciones


def tarjeta(
    numero: int | str,
    nombre: str,
    archivo: Path,
    nota: str,
    carpeta: Path,
    cache: CacheProbe | None = None,
) -> str:
    base = nombre.rsplit(".", 1)[0].replace("/", "__")
    info = probar(archivo, cache=cache)
    etiquetas = []
    if archivo.suffix.lower() in VIDEOS:
        tipo = "video"
        imagenes = []
        for i, posicion in enumerate(POSICIONES):
            destino = carpeta / f"{base}_{i}.jpg"
            fotograma(archivo, destino, info["duracion"] * posicion)
            imagenes.append(destino.name)
        etiquetas.append(f"{info['duracion']:.0f} s")
        if info["fps"] >= 50:
            etiquetas.append(f"cámara lenta ({info['fps']} fps)")
    else:
        tipo = "foto"
        destino = carpeta / f"{base}.jpg"
        fotograma(archivo, destino)
        imagenes = [destino.name]
    if not info["vertical"]:
        etiquetas.append("horizontal")

    imgs = "".join(f'<img loading="lazy" src="miniaturas/{quote(i)}">' for i in imagenes)
    spans = "".join(f"<span>{html.escape(e)}</span>" for e in etiquetas)
    nota_html = f"<i>{html.escape(nota)}</i>" if nota else ""
    return (
        f'<figure class="tarjeta" data-tipo="{tipo}" data-src="../originales/{quote(nombre)}">'
        f'<div class="imgs">{imgs}</div>'
        f'<figcaption><b>{numero}</b>{spans}<small>{html.escape(nombre)}</small>{nota_html}</figcaption>'
        f"</figure>"
    )


PAGINA = """<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{titulo}</title>
<style>
  body {{ margin: 0; padding: 16px; background: #16181d; color: #e8e8ea; font: 14px system-ui, sans-serif; }}
  h1 {{ margin: 0 0 4px; font-size: 22px; }}
  h2 {{ margin: 28px 0 10px; font-size: 17px; color: #f0b44c; border-bottom: 1px solid #333; padding-bottom: 4px; }}
  .resumen {{ color: #9a9ca3; margin-bottom: 8px; }}
  .grilla {{ display: flex; flex-wrap: wrap; gap: 12px; }}
  .tarjeta {{ margin: 0; background: #22252c; border-radius: 8px; padding: 6px; cursor: pointer; max-width: 100%; }}
  .tarjeta:hover {{ outline: 2px solid #f0b44c; }}
  .tarjeta[data-tipo="video"] .imgs {{ border-left: 3px solid #4c9af0; padding-left: 3px; }}
  .imgs {{ display: flex; gap: 3px; }}
  .imgs img {{ height: 160px; border-radius: 4px; display: block; }}
  figcaption {{ margin-top: 6px; display: flex; flex-wrap: wrap; gap: 4px 6px; align-items: baseline; max-width: 300px; }}
  figcaption b {{ font-size: 18px; color: #f0b44c; }}
  figcaption span {{ background: #333843; border-radius: 4px; padding: 1px 6px; font-size: 12px; }}
  figcaption small {{ color: #7d808a; font-size: 11px; width: 100%; word-break: break-all; }}
  figcaption i {{ width: 100%; color: #c9cbd1; }}
  #visor {{ position: fixed; inset: 0; background: rgba(0,0,0,.88); display: flex; align-items: center; justify-content: center; }}
  #visor[hidden] {{ display: none; }}
  #visor video, #visor img {{ max-width: 95vw; max-height: 92vh; }}
</style>
</head>
<body>
<h1>{titulo}</h1>
<div class="resumen">{resumen} · Haz clic en una miniatura para verla en grande.</div>
{bloques}
<div id="visor" hidden></div>
<script>
  const visor = document.getElementById('visor');
  const cerrar = () => {{ visor.hidden = true; visor.replaceChildren(); }};
  document.querySelectorAll('.tarjeta').forEach(t => t.addEventListener('click', () => {{
    const el = document.createElement(t.dataset.tipo === 'video' ? 'video' : 'img');
    el.src = t.dataset.src;
    if (t.dataset.tipo === 'video') {{ el.controls = true; el.autoplay = true; }}
    el.addEventListener('click', e => e.stopPropagation());
    visor.replaceChildren(el);
    visor.hidden = false;
  }}));
  visor.addEventListener('click', cerrar);
  document.addEventListener('keydown', e => {{ if (e.key === 'Escape') cerrar(); }});
</script>
</body>
</html>
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Genera una página con miniaturas de un proyecto.")
    parser.add_argument("proyecto", type=Path)
    parser.add_argument("--workers", type=int, default=MAX_WORKERS,
                        help=f"hilos en paralelo para extraer miniaturas (por defecto {MAX_WORKERS})")
    args = parser.parse_args()
    proyecto = args.proyecto
    workers = max(1, min(args.workers, 8))
    originales = proyecto / "originales"
    carpeta = proyecto / "trabajo" / "miniaturas"
    carpeta.mkdir(parents=True, exist_ok=True)

    archivos = {
        a.relative_to(originales).as_posix(): a
        for a in sorted(originales.rglob("*"))
        if a.suffix.lower() in VIDEOS | FOTOS
    }
    secciones = leer_orden(proyecto / "orden.txt", archivos)

    tareas = []
    numero = 0
    for sec_idx, (_, elementos) in enumerate(secciones):
        for elem_idx, (nombre, nota) in enumerate(elementos):
            propio = re.fullmatch(r"[A-Za-z]\d+", Path(nombre).stem)
            if not propio:
                numero += 1
            etiqueta = propio[0] if propio else numero
            tareas.append((sec_idx, elem_idx, etiqueta, nombre, archivos[nombre], nota))

    resultados: list[list[str]] = [[""] * len(elementos) for _, elementos in secciones]
    lock_impresion = threading.Lock()
    completados = 0
    total = len(tareas)

    with CacheProbe(proyecto) as cache:
        def procesar_tarea(tarea: tuple) -> tuple[int, int, str]:
            nonlocal completados
            sec_idx, elem_idx, etiqueta, nombre, archivo, nota = tarea
            html_tarjeta = tarjeta(etiqueta, nombre, archivo, nota, carpeta, cache=cache)
            with lock_impresion:
                completados += 1
                print(f"\r[{completados}/{total}] {etiqueta} {nombre}".ljust(76), end="", flush=True)
            return sec_idx, elem_idx, html_tarjeta

        if workers == 1 or total <= 1:
            for tarea in tareas:
                sec_idx, elem_idx, html_tarjeta = procesar_tarea(tarea)
                resultados[sec_idx][elem_idx] = html_tarjeta
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for sec_idx, elem_idx, html_tarjeta in pool.map(procesar_tarea, tareas):
                    resultados[sec_idx][elem_idx] = html_tarjeta
    print()

    bloques = []
    for (titulo, _), tarjetas in zip(secciones, resultados):
        encabezado = f"<h2>{html.escape(titulo)}</h2>" if titulo else ""
        bloques.append(f'{encabezado}<div class="grilla">{"".join(tarjetas)}</div>')

    videos = sum(1 for a in archivos.values() if a.suffix.lower() in VIDEOS)
    resumen = f"{videos} videos · {len(archivos) - videos} fotos"
    salida = proyecto / "trabajo" / "miniaturas.html"
    salida.write_text(
        PAGINA.format(titulo=html.escape(proyecto.name), resumen=resumen, bloques="\n".join(bloques)),
        encoding="utf-8",
    )
    print(f"Listo: {salida}")


if __name__ == "__main__":
    main()
