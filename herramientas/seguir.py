# /// script
# requires-python = ">=3.12"
# dependencies = ["opencv-contrib-python-headless"]
# ///
"""Sigue algo que se mueve en un clip (una placa, una cara), guarda las zonas en `trabajo/placas.json`
y propone la opción `tapar=` de montar.py.

Uso:
  uv run herramientas/seguir.py proyectos/<proyecto> CLIP --desde SEG --hasta SEG --placa ANCLAS [--placa ...]
                                [--nota TEXTO] [--reemplazar] [--no-guardar] [--archivo trabajo/placas.json]
  uv run herramientas/seguir.py proyectos/<proyecto> CLIP --fija "X,Y,ANCHO,ALTO" [--fija ...]
                                [--nota TEXTO] [--reemplazar] [--no-guardar]

  - CLIP: ruta relativa a `originales/`.
  - --desde / --hasta: el tramo del clip que sale en el video (la toma).
  - --placa: dónde está la cosa en uno o más segundos del clip: `SEG,X,Y,ANCHO,ALTO` (esquina superior
    izquierda y tamaño, en píxeles del original), varias separadas por `;`. Cada una es un ancla: el
    seguimiento vuelve a empezar ahí (útil si se pierde o si la placa cambia mucho). Para tapar varias
    cosas, repetir --placa.
  - --fija: zona estática `X,Y,ANCHO,ALTO` (esquina superior izquierda y tamaño) para fotos o planos fijos.

Desde cada ancla, el seguidor (CSRT de OpenCV) avanza cuadro a cuadro hasta la siguiente ancla o el final
del tramo; desde la primera, también retrocede hasta el inicio. Se detiene si la pierde o si sale del
cuadro. Guarda/actualiza `trabajo/placas.json` (salvo `--no-guardar`), imprime `tapar=` por placa y
guarda `trabajo/seguir_<clip>.jpg` para revisar a ojo.
"""

import argparse
from pathlib import Path

import cv2
import numpy as np

from placas import actualizar_clip, formatear_opcion_tapar

MARGEN = 1.5  # el recuadro que tapa es esta vez más grande que la placa
CADA = 0.1  # segundos entre puntos de la opción tapar


def leer_cuadros(ruta: Path, desde: float, hasta: float) -> list[tuple[float, np.ndarray]]:
    captura = cv2.VideoCapture(str(ruta))
    cuadros = []
    while True:
        ok, imagen = captura.read()
        if not ok:
            break
        t = captura.get(cv2.CAP_PROP_POS_MSEC) / 1000
        if t > hasta + 0.05:
            break
        if t >= desde - 0.05:
            cuadros.append((t, imagen))
    return cuadros


def fuera(caja: tuple, forma: tuple) -> bool:
    x, y, w, h = caja
    alto, ancho = forma[:2]
    return x + w < 8 or y + h < 8 or x > ancho - 8 or y > alto - 8


def seguir(cuadros: list, anclas: list[tuple[float, ...]]) -> dict[int, tuple]:
    """Caja de la placa en cada cuadro donde se pudo seguir: {índice del cuadro: (x, y, w, h)}."""
    def indice(t: float) -> int:
        return min(range(len(cuadros)), key=lambda i: abs(cuadros[i][0] - t))

    posiciones = [indice(a[0]) for a in anclas]
    cajas = {}
    for k, (inicio, ancla) in enumerate(zip(posiciones, anclas)):
        tramos = [(1, posiciones[k + 1] if k + 1 < len(posiciones) else len(cuadros) - 1)]
        if k == 0:
            tramos.append((-1, 0))
        for paso, limite in tramos:
            seguidor = cv2.TrackerCSRT.create()
            caja = tuple(int(v) for v in ancla[1:])
            seguidor.init(cuadros[inicio][1], caja)
            cajas[inicio] = caja
            i = inicio
            while i != limite:
                i += paso
                ok, caja = seguidor.update(cuadros[i][1])
                if not ok or fuera(caja, cuadros[i][1].shape):
                    break
                cajas.setdefault(i, tuple(caja))
    return dict(sorted(cajas.items()))


def opcion_tapar(cuadros: list, cajas: dict[int, tuple], desde: float, hasta: float) -> tuple[str, int, int, list]:
    """La opción tapar: el centro cada CADA segundos. El recuadro se mantiene quieto un poco antes y
    después de donde se siguió la placa (o hasta el borde del tramo, si se siguió hasta ahí), para que
    no asome en los cuadros de los extremos."""
    ancho = round(max(c[2] for c in cajas.values()) * MARGEN)
    alto = round(max(c[3] for c in cajas.values()) * MARGEN)
    indices = list(cajas)
    elegidos, siguiente = [], cuadros[indices[0]][0]
    for i in indices:
        if cuadros[i][0] >= siguiente - 0.001 or i == indices[-1]:
            elegidos.append(i)
            siguiente = cuadros[i][0] + CADA
    puntos = [(cuadros[i][0], max(cajas[i][0] + cajas[i][2] / 2, 0), max(cajas[i][1] + cajas[i][3] / 2, 0))
              for i in elegidos]
    antes = desde - 0.2 if indices[0] == 0 else puntos[0][0] - CADA
    despues = hasta + 0.2 if indices[-1] == len(cuadros) - 1 else puntos[-1][0] + CADA
    puntos = [(max(antes, 0), *puntos[0][1:]), *puntos, (despues, *puntos[-1][1:])]
    puntos_json = [[round(float(t), 2), round(float(x)), round(float(y))] for t, x, y in puntos]
    opcion = formatear_opcion_tapar({"ancho": ancho, "alto": alto, "puntos": puntos_json})
    return opcion, ancho, alto, puntos_json


def hoja(cuadros: list, recuadros: list[tuple[dict, int, int]], destino: Path) -> None:
    """Fotogramas cada 0,1 s con el recuadro que se va a tapar, para revisar a ojo."""
    miniaturas, siguiente = [], cuadros[0][0]
    for i, (t, imagen) in enumerate(cuadros):
        if t < siguiente - 0.001:
            continue
        siguiente = t + CADA
        copia = imagen.copy()
        for cajas, ancho, alto in recuadros:
            if i in cajas:
                x, y, w, h = cajas[i]
                cx, cy = x + w / 2, y + h / 2
                cv2.rectangle(copia, (int(cx - ancho / 2), int(cy - alto / 2)),
                              (int(cx + ancho / 2), int(cy + alto / 2)), (0, 0, 255), 4)
        escala = 240 / copia.shape[1]
        copia = cv2.resize(copia, None, fx=escala, fy=escala)
        cv2.putText(copia, f"{t:.2f}", (6, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
        miniaturas.append(copia)
    columnas = 8
    while len(miniaturas) % columnas:
        miniaturas.append(np.zeros_like(miniaturas[0]))
    filas = [np.hstack(miniaturas[j:j + columnas]) for j in range(0, len(miniaturas), columnas)]
    cv2.imwrite(str(destino), np.vstack(filas))


def main() -> None:
    parser = argparse.ArgumentParser(description="Sigue placas en un clip, actualiza trabajo/placas.json e imprime tapar=.")
    parser.add_argument("proyecto", type=Path)
    parser.add_argument("clip")
    parser.add_argument("--desde", type=float)
    parser.add_argument("--hasta", type=float)
    parser.add_argument("--placa", action="append", default=[])
    parser.add_argument("--fija", action="append", default=[],
                        help="zona fija X,Y,ANCHO,ALTO (esquina superior izquierda y tamaño)")
    parser.add_argument("--nota", default="", help="nota descriptiva para guardar en trabajo/placas.json")
    parser.add_argument("--reemplazar", action="store_true",
                        help="reemplazar todas las reglas previas de este clip en trabajo/placas.json")
    parser.add_argument("--no-guardar", action="store_true",
                        help="solo imprimir tapar= y hoja de revisión, sin modificar trabajo/placas.json")
    parser.add_argument("--archivo", type=Path, help="ruta alternativa a trabajo/placas.json")
    args = parser.parse_args()

    if not args.placa and not args.fija:
        parser.error("indica al menos una --placa o --fija")

    reglas_nuevas = []
    if args.placa:
        if args.desde is None or args.hasta is None:
            parser.error("--placa requiere --desde y --hasta")
        cuadros = leer_cuadros(args.proyecto / "originales" / args.clip, args.desde, args.hasta)
        recuadros = []
        for placa in args.placa:
            anclas = sorted(tuple(float(n) for n in a.split(",")) for a in placa.split(";"))
            cajas = seguir(cuadros, anclas)
            opcion, ancho, alto, puntos_json = opcion_tapar(cuadros, cajas, args.desde, args.hasta)
            t0, t1 = cuadros[min(cajas)][0], cuadros[max(cajas)][0]
            print(f"# seguida de {t0:.2f} a {t1:.2f} s ({len(cajas)} de {len(cuadros)} cuadros)")
            print(opcion)
            recuadros.append((cajas, ancho, alto))
            regla = {
                "ancho": ancho,
                "alto": alto,
                "puntos": puntos_json,
                "desde": round(args.desde, 3),
                "hasta": round(args.hasta, 3),
            }
            if args.nota:
                regla["nota"] = args.nota
            reglas_nuevas.append(regla)
        destino = args.proyecto / "trabajo" / f"seguir_{Path(args.clip).stem}.jpg"
        destino.parent.mkdir(parents=True, exist_ok=True)
        hoja(cuadros, recuadros, destino)
        print(f"Revisar: {destino}")

    for fija in args.fija:
        x, y, w, h = (float(n) for n in fija.split(","))
        ancho, alto = round(w * MARGEN), round(h * MARGEN)
        puntos_json = [[None, round(x + w / 2), round(y + h / 2)]]
        regla = {"ancho": ancho, "alto": alto, "puntos": puntos_json}
        if args.nota:
            regla["nota"] = args.nota
        print(formatear_opcion_tapar(regla))
        reglas_nuevas.append(regla)

    if not args.no_guardar and reglas_nuevas:
        guardado = actualizar_clip(
            args.proyecto,
            args.clip,
            reglas_nuevas,
            desde=args.desde,
            hasta=args.hasta,
            reemplazar=args.reemplazar,
            archivo=args.archivo,
        )
        print(f"Guardado en {guardado}")


if __name__ == "__main__":
    main()
