# /// script
# requires-python = ">=3.12"
# ///
"""Propone un montaje a partir de un plan: qué secciones de orden.txt van en qué parte de la canción.

Uso: uv run herramientas/proponer.py proyectos/<proyecto> PLAN.txt [--salida MONTAJE.txt]

El plan empieza con `cancion: trabajo/cancion_x.json` y sigue, en orden, con una línea por tramo:

    secciones  frases  golpes  [fotos|videos]  [# nota]

  - secciones: números de sección de orden.txt, separados por comas (`8,9`).
  - frases: cuántas frases de la canción ocupa el tramo (`0.5` = 8 golpes), o golpes sueltos con `g` (`7g`).
  - golpes: cuánto dura cada toma (16 = frase entera, 8, 4, 2, 1).
  - fotos / videos: usar solo fotos o solo videos. Por defecto, las tomas de 3 s o más llevan solo videos.
  - repaso: el tramo elige entre todo el material de sus secciones, aunque ya se haya usado en otro tramo
    (para un repaso rápido del viaje).

Además, en el plan:
  - una línea de montaje (`archivo  golpes  [opciones]`) fija esa toma tal cual, y ese archivo no se
    vuelve a elegir en otro tramo;
  - `contar_desde_golpe: 0` empieza a contar desde el primer golpe de la canción, para cortar durante
    la entrada (por defecto se cuenta desde la primera frase y la entrada la absorbe la primera toma).

Las tomas de cada tramo se reparten a lo largo de sus secciones en orden cronológico. Si una sección
aparece en varios tramos, sus archivos se dividen entre ellos en orden. Un clip largo puede aportar
varias tomas (tramos distintos del clip). Las notas de orden.txt con `girar=±90` pasan como opción, y
lo marcado "no sirve" o "no usar" se descarta. Otras líneas `clave: valor` del plan (p. ej.
`fundido_final: 3`) pasan tal cual al montaje.

Resultado: `montaje.txt` (o --salida) listo para montar.py; conviene revisarlo y retocarlo a mano.
"""

import argparse
import json
import re
import sys
from pathlib import Path

from medios import CacheProbe
from miniaturas import FOTOS, VIDEOS, leer_orden, probar

GOLPES_POR_FRASE = 16
LINEA_TRAMO = re.compile(r"^(?P<secciones>\d+(?:,\d+)*)\s+(?P<frases>\d+g|[\d.]+)\s+(?P<golpes>\d+)"
                         r"(?P<opciones>(?:\s+(?:fotos|videos|repaso))*)$")
LINEA_FIJA = re.compile(r"^(?P<archivo>.+?\.\w{3,4})\s+(?P<golpes>\d+)\b")


def leer_plan(ruta: Path) -> tuple[Path, int | None, list[str], list[dict]]:
    cancion, contar_desde, directivas, tramos = None, None, [], []
    for numero, linea in enumerate(ruta.read_text(encoding="utf-8").splitlines(), 1):
        linea, _, nota = (parte.strip() for parte in linea.partition("#"))
        if not linea:
            continue
        if linea.startswith("cancion:"):
            cancion = Path(linea.split(":", 1)[1].strip())
        elif linea.startswith("contar_desde_golpe:"):
            contar_desde = int(linea.split(":", 1)[1])
        elif re.match(r"^[a-z_]+:", linea):
            directivas.append(linea)
        elif partes := LINEA_TRAMO.match(linea):
            frases = partes["frases"]
            total = int(frases[:-1]) if frases.endswith("g") else round(float(frases) * GOLPES_POR_FRASE)
            golpes = int(partes["golpes"])
            if total % golpes:
                sys.exit(f"{ruta.name}, línea {numero}: {total} golpes no se dividen en tomas de {golpes}")
            opciones = partes["opciones"].split()
            tipo = next((o for o in opciones if o in ("fotos", "videos")), None)
            tramos.append({"secciones": [int(s) for s in partes["secciones"].split(",")], "golpes": golpes,
                           "total_golpes": total, "tomas": total // golpes, "tipo": tipo,
                           "repaso": "repaso" in opciones, "linea": numero})
        elif partes := LINEA_FIJA.match(linea):
            tramos.append({"fija": linea + (f"  # {nota}" if nota else ""), "archivo": partes["archivo"],
                           "total_golpes": int(partes["golpes"]), "tomas": 1, "linea": numero})
        else:
            sys.exit(f"{ruta.name}, línea {numero}: no entiendo '{linea}'")
    if cancion is None:
        sys.exit(f"{ruta.name}: falta la línea 'cancion: trabajo/cancion_x.json'")
    return cancion, contar_desde, directivas, tramos


def candidatos(elementos: list[dict], segundos: float, tipo: str | None, estricto: bool) -> list[dict]:
    """Posibles tomas: cada foto es una; cada video da una o más (tramos distintos del clip)."""
    salida = []
    for e in elementos:
        if e["foto"]:
            if tipo == "videos" or (estricto and tipo is None and segundos >= 3):
                continue
            salida.append({**e, "desde": None})
            continue
        if tipo == "fotos":
            continue
        duracion = e["info"]["duracion"]
        if estricto and duracion < segundos * 0.9:
            continue
        partes = max(1, min(3, int(duracion // segundos)))
        margen = (duracion - partes * segundos) / 2
        for j in range(partes):
            desde = min(max(0.3, margen + j * segundos), max(duracion - segundos, 0))
            salida.append({**e, "desde": round(desde, 1)})
    return salida


def elegir(lista: list[dict], cantidad: int) -> list[dict]:
    """`cantidad` elementos repartidos de forma pareja a lo largo de la lista (repite si no alcanzan)."""
    if not lista:
        return []
    if cantidad == 1:
        return [lista[len(lista) // 2]]
    if cantidad > len(lista):
        return [lista[i * len(lista) // cantidad] for i in range(cantidad)]
    return [lista[round(i * (len(lista) - 1) / (cantidad - 1))] for i in range(cantidad)]


def variar(elegidas: list[dict], reserva: list[dict], usados: set[str], orden: dict[str, int],
           anterior: str | None) -> list[dict]:
    """Evita el mismo archivo dos veces seguidas (también contra `anterior`, la última toma del tramo
    previo): lo cambia por el candidato de la reserva más cercano en el tiempo que no se haya usado."""
    resultado = list(elegidas)
    for i in range(len(resultado)):
        previo = resultado[i - 1]["nombre"] if i else anterior
        if resultado[i]["nombre"] != previo:
            continue
        en_uso = usados | {e["nombre"] for e in resultado}
        siguiente = resultado[i + 1]["nombre"] if i + 1 < len(resultado) else None
        libres = [c for c in reserva if c["nombre"] not in en_uso] or \
                 [c for c in reserva if c["nombre"] not in (previo, siguiente)]
        if libres:
            resultado[i] = min(libres, key=lambda c: abs(orden[c["nombre"]] - orden[resultado[i]["nombre"]]))
    return resultado


def main() -> None:
    parser = argparse.ArgumentParser(description="Propone un montaje a partir de un plan.")
    parser.add_argument("proyecto", type=Path)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--salida", type=Path)
    args = parser.parse_args()
    proyecto = args.proyecto
    ruta_cancion, contar_desde, directivas, tramos = leer_plan(args.plan)
    cancion = json.loads((proyecto / ruta_cancion).read_text(encoding="utf-8"))
    golpes = cancion["golpes"]

    originales = proyecto / "originales"
    archivos = {a.relative_to(originales).as_posix(): a for a in sorted(originales.rglob("*"))
                if a.suffix.lower() in VIDEOS | FOTOS}
    fijos = {t["archivo"] for t in tramos if "fija" in t}
    for archivo in fijos - archivos.keys():
        sys.exit(f"{args.plan.name}: no existe originales/{archivo}")
    elementos_por_seccion = {}
    with CacheProbe(proyecto) as cache:
        for numero, (titulo, lista) in enumerate(leer_orden(proyecto / "orden.txt", archivos), 1):
            elementos_por_seccion[numero] = [
                {"nombre": n, "nota": nota, "foto": archivos[n].suffix.lower() in FOTOS,
                 "info": probar(archivos[n], cache=cache), "titulo": titulo}
                for n, nota in lista if "no sirve" not in nota and "no usar" not in nota and n not in fijos
            ]

    def tiempo(g: int) -> float:
        return golpes[min(g, len(golpes) - 1)]

    # Dónde cae cada tramo en la canción, cuánto dura cada toma y qué tipo de material admite.
    golpe = cancion["fase"] if contar_desde is None else contar_desde
    for t in tramos:
        t["inicio"], t["golpe"] = (tiempo(golpe) if golpe else 0.0), golpe
        golpe += t["total_golpes"]
        if "fija" not in t:
            t["segundos"] = max(tiempo(g + t["golpes"]) - tiempo(g) for g in range(t["golpe"], golpe, t["golpes"]))
            t["usa"] = {"video": t["tipo"] != "fotos",
                        "foto": t["tipo"] == "fotos" or (t["tipo"] is None and t["segundos"] < 3)}

    # Si una sección aparece en varios tramos, sus videos y sus fotos se reparten en orden entre los
    # tramos que pueden usarlos. Un tramo de repaso toma de las secciones completas, sin quitar material.
    automaticos = [t for t in tramos if "fija" not in t and not t["repaso"]]
    for t in tramos:
        if t.get("repaso"):
            t["elementos"] = [e for s in t["secciones"] for e in elementos_por_seccion[s]]
        elif "fija" not in t:
            t["elementos"] = []
    for numero, elementos in elementos_por_seccion.items():
        for clase, es_foto in (("video", False), ("foto", True)):
            del_tipo = [e for e in elementos if e["foto"] == es_foto]
            usos = [t for t in automaticos if numero in t["secciones"] and t["usa"][clase]] or \
                   [t for t in automaticos if numero in t["secciones"]][:1]
            total, acumulado, n = sum(t["tomas"] for t in usos), 0, len(del_tipo)
            for t in usos:
                inicio, acumulado = acumulado, acumulado + t["tomas"]
                a, b = round(inicio * n / total), round(acumulado * n / total)
                if b <= a and n:  # que ningún tramo se quede vacío por el redondeo
                    a = min(a, n - 1)
                    b = a + 1
                t["elementos"] += del_tipo[a:b]
    orden_global = {e["nombre"]: i for i, e in enumerate(e for s in elementos_por_seccion.values() for e in s)}
    for t in automaticos:
        t["elementos"].sort(key=lambda e: orden_global[e["nombre"]])

    lineas = [f"# Propuesto por proponer.py desde {args.plan.name} ({Path(cancion['cancion']).name})",
              f"cancion: {ruta_cancion.as_posix()}", *directivas]
    if contar_desde is not None:
        lineas.append(f"contar_desde_golpe: {contar_desde}")
    usados, anterior = set(fijos), None
    for t in tramos:
        if "fija" in t:
            lineas.append(t["fija"])
            anterior = t["archivo"]
            continue
        elementos, segundos, inicio = t["elementos"], t["segundos"], t["inicio"]
        de_las_secciones = [e for s in t["secciones"] for e in elementos_por_seccion[s]]
        lista = candidatos(elementos, segundos, t["tipo"], estricto=True)
        if len(lista) < t["tomas"]:
            lista = candidatos(elementos, segundos, t["tipo"], estricto=False)
            print(f"Aviso: el tramo de la línea {t['linea']} tiene poco material: se usan clips cortos o se repiten")
        if not lista:
            elementos = de_las_secciones
            lista = candidatos(elementos, segundos, t["tipo"], estricto=False)
            print(f"Aviso: el tramo de la línea {t['linea']} toma material de toda su sección (puede repetir)")
        sin_usar = [c for c in lista if c["nombre"] not in usados]
        if not t["repaso"] and len(sin_usar) >= t["tomas"]:
            lista = sin_usar
        reserva = candidatos(de_las_secciones, segundos, t["tipo"], estricto=True) or \
                  candidatos(de_las_secciones, segundos, t["tipo"], estricto=False)
        elegidas = variar(elegir(lista, t["tomas"]), reserva, usados, orden_global, anterior)
        if not elegidas:
            sys.exit(f"{args.plan.name}, línea {t['linea']}: no hay material para este tramo")
        usados |= {e["nombre"] for e in elegidas}
        anterior = elegidas[-1]["nombre"]
        titulos = " + ".join(dict.fromkeys(e["titulo"] for e in elementos))
        lineas.append(f"\n# {titulos} — tomas de {t['golpes']} golpes desde {int(inicio // 60)}:{inicio % 60:04.1f}")
        for e in elegidas:
            opciones = [f"desde={e['desde']}"] if e["desde"] else []
            if girar := re.search(r"girar=(-?90)", e["nota"]):
                opciones.append(f"girar={girar[1]}")
            nota = f"  # {e['nota']}" if e["nota"] else ""
            lineas.append(f"{e['nombre']}  {t['golpes']}  {' '.join(opciones)}".rstrip() + nota)

    salida = args.salida or proyecto / "montaje.txt"
    salida.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    fin_frases = cancion["fase"] + len(cancion["frases"]) * GOLPES_POR_FRASE
    print(f"Listo: {salida} ({sum(t['tomas'] for t in tramos)} tomas)")
    if golpe != fin_frases:
        print(f"Aviso: el plan llega al golpe {golpe} y la última frase de la canción termina en el {fin_frases} "
              f"({(golpe - fin_frases) / GOLPES_POR_FRASE:+.1f} frases)")


if __name__ == "__main__":
    main()
