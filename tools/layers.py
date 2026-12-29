# /// script
# requires-python = ">=3.12"
# dependencies = ["opencv-contrib-python-headless", "pillow"]
# ///
"""Capas sobre un video ya montado: títulos animados, mapa de la ruta, efectos al ritmo y looks.

Es una biblioteca: la usa un guion de cada proyecto (p. ej. `projects/<p>/experimentos.py`), que dice qué
tramo del video procesar y qué capas poner. Cada capa es una función `(cuadro, t) -> cuadro`, donde `cuadro`
es una imagen BGR de OpenCV y `t` el segundo del video final (que coincide con el de la canción). FFmpeg
lee y escribe el video y copia el audio del mismo tramo.

  - Titulo: texto que entra (las letras se abren, sube o se desliza), se queda y se desvanece.
  - Mapa: el mapa de la ruta (OpenStreetMap, estilo oscuro de CARTO) que aparece en algunos momentos y va
    dibujando el recorrido; en un recuadro, desvanecido en los bordes o solo la ruta flotando.
  - AlRitmo: zoom que late en los momentos indicados (p. ej. en cada corte), destellos y, si se pide,
    movimiento lento en las fotos.
"""

import math
import subprocess
import sys
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ANCHO, ALTO, FPS = 1080, 1920, 30
FUENTES_PROYECTO = Path(__file__).resolve().parent.parent / "assets" / "fonts"
FUENTES = Path("C:/Windows/Fonts")


# ---------- Texto ----------

def fuente(nombre: str | Path, tamano: int, variante: str | None = None) -> ImageFont.FreeTypeFont:
    """Fuente por ruta directa, nombre en `assets/fonts/` o en `C:/Windows/Fonts`; `variante` para
    fuentes variables (p. ej. Bahnschrift: 'Bold Condensed', 'SemiLight')."""
    candidata = Path(nombre)
    if candidata.exists():
        ruta = candidata
    elif (FUENTES_PROYECTO / candidata).exists():
        ruta = FUENTES_PROYECTO / candidata
    else:
        ruta = FUENTES / candidata
    f = ImageFont.truetype(str(ruta), tamano)
    if variante:
        f.set_variation_by_name(variante)
    return f


def texto(contenido: str, f: ImageFont.FreeTypeFont, color=(255, 255, 255), espaciado: float = 0,
          sombra: float = 0.6, borde: int = 0, color_borde=(0, 0, 0)) -> np.ndarray:
    """Imagen BGRA del texto, con un halo oscuro suave para que se lea sobre cualquier fondo.
    `espaciado`: píxeles extra entre letras. `borde`: grosor de un contorno de `color_borde`."""
    anchos = [f.getlength(c) for c in contenido]
    ascenso, descenso = f.getmetrics()
    margen = max(10, f.size // 3) + borde
    w = int(sum(anchos) + espaciado * max(len(contenido) - 1, 0)) + 2 * margen
    h = ascenso + descenso + 2 * margen

    def dibujar(grosor: int) -> Image.Image:
        mascara = Image.new("L", (w, h), 0)
        dibujo = ImageDraw.Draw(mascara)
        x = margen
        for c, a in zip(contenido, anchos):
            dibujo.text((x, margen), c, font=f, fill=255, stroke_width=grosor, stroke_fill=255)
            x += a + espaciado
        return mascara

    mascara = dibujar(0)
    contorno = dibujar(borde) if borde else mascara
    capa = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    if sombra:
        halo = contorno.filter(ImageFilter.GaussianBlur(margen / 2.5)).point(lambda v: int(v * sombra))
        capa.putalpha(halo)
    if borde:
        trazo = Image.new("RGBA", (w, h), (*color_borde, 0))
        trazo.putalpha(contorno)
        capa = Image.alpha_composite(capa, trazo)
    relleno = Image.new("RGBA", (w, h), (*color, 0))
    relleno.putalpha(mascara)
    capa = Image.alpha_composite(capa, relleno)
    return np.array(capa)[:, :, [2, 1, 0, 3]]


def pegar(cuadro: np.ndarray, bgra: np.ndarray, x: float, y: float, opacidad: float = 1.0) -> None:
    """Pega una imagen BGRA sobre el cuadro con su esquina superior izquierda en (x, y)."""
    if opacidad <= 0:
        return
    h, w = bgra.shape[:2]
    x, y = int(round(x)), int(round(y))
    x0, y0, x1, y1 = max(x, 0), max(y, 0), min(x + w, cuadro.shape[1]), min(y + h, cuadro.shape[0])
    if x1 <= x0 or y1 <= y0:
        return
    trozo = bgra[y0 - y:y1 - y, x0 - x:x1 - x]
    a = trozo[:, :, 3:4].astype(np.float32) * (min(opacidad, 1.0) / 255)
    zona = cuadro[y0:y1, x0:x1].astype(np.float32)
    cuadro[y0:y1, x0:x1] = (zona + (trozo[:, :, :3] - zona) * a).astype(np.uint8)


def suave(x: float) -> float:
    """De 0 a 1 frenando al final (ease-out cúbico); fuera de [0, 1] se queda en el extremo."""
    x = min(max(x, 0.0), 1.0)
    return 1 - (1 - x) ** 3


@dataclass
class Linea:
    contenido: str
    fuente: ImageFont.FreeTypeFont
    espaciado: float = 0
    color: tuple = (255, 255, 255)


@dataclass
class Titulo:
    """Texto de una o más líneas que entra, se queda y se desvanece.

    animacion: 'abrir' (las letras se separan mientras aparecen), 'subir' (sube un poco al aparecer) o
    'deslizar' (entra desde la izquierda). x=None centra cada línea; si no, es el borde izquierdo.
    y es el centro vertical del bloque."""
    lineas: list[Linea]
    inicio: float
    fin: float
    y: float
    x: float | None = None
    animacion: str = "subir"
    entrada: float = 0.7
    salida: float = 0.5
    separacion: int = 0
    escalonado: float = 0.15  # cada línea entra un poco después que la anterior
    _cache: dict = field(default_factory=dict, repr=False)

    def _imagen(self, i: int, abierto: float = 1.0) -> np.ndarray:
        linea = self.lineas[i]
        clave = (i, round(abierto, 2))
        if clave not in self._cache:
            espaciado = linea.espaciado * (0.35 + 0.65 * abierto) if self.animacion == "abrir" else linea.espaciado
            self._cache[clave] = texto(linea.contenido, linea.fuente, linea.color, espaciado)
        return self._cache[clave]

    def __call__(self, cuadro: np.ndarray, t: float) -> np.ndarray:
        if not self.inicio <= t < self.fin:
            return cuadro
        alturas = [self._imagen(i).shape[0] for i in range(len(self.lineas))]
        y = self.y - (sum(alturas) + self.separacion * (len(alturas) - 1)) / 2
        salida = suave((self.fin - t) / self.salida)
        for i, alto in enumerate(alturas):
            avance = suave((t - self.inicio - i * self.escalonado) / self.entrada)
            imagen = self._imagen(i, avance if self.animacion == "abrir" else 1.0)
            ancho = imagen.shape[1]
            x = (ANCHO - ancho) / 2 if self.x is None else self.x
            dy = 0
            if self.animacion == "subir":
                dy = 40 * (1 - avance)
            elif self.animacion == "deslizar":
                x -= (ancho + (self.x or 0)) * (1 - avance)
            pegar(cuadro, imagen, x, y + dy, min(avance * 1.4, 1.0) * salida)
            y += alto + self.separacion
        return cuadro


@dataclass
class Palabra:
    contenido: str
    inicio: float
    fin: float
    fuente: ImageFont.FreeTypeFont
    color: tuple = (255, 255, 255)
    color_borde: tuple = (0, 0, 0)
    borde: int = 0
    y: float = ALTO / 2  # centro vertical
    espaciado: float = 0


class Palabras:
    """Palabras que explotan al ritmo: cada una entra en su golpe más grande, rebota a su tamaño y se
    corta cuando empieza la siguiente (o se desvanece al final si es la última)."""

    def __init__(self, palabras: list[Palabra], rebote: float = 0.22, salida: float = 0.35):
        self.palabras, self.rebote, self.salida = palabras, rebote, salida
        self.imagenes = [texto(p.contenido, p.fuente, p.color, p.espaciado, sombra=0.7, borde=p.borde,
                               color_borde=p.color_borde) for p in palabras]

    def __call__(self, cuadro: np.ndarray, t: float) -> np.ndarray:
        for p, imagen in zip(self.palabras, self.imagenes):
            if not p.inicio <= t < p.fin:
                continue
            x = min((t - p.inicio) / self.rebote, 1.0)
            # Empieza al 160 % y rebota un poco por debajo del tamaño final antes de asentarse
            escala = 1 + 0.6 * (1 - x) ** 2 - 0.08 * math.sin(math.pi * x) * (1 - x)
            opacidad = min((t - p.inicio) / 0.05, 1.0) * suave((p.fin - t) / self.salida)
            h, w = imagen.shape[:2]
            img = cv2.resize(imagen, (max(int(w * escala), 1), max(int(h * escala), 1)), interpolation=cv2.INTER_LINEAR)
            pegar(cuadro, img, (ANCHO - img.shape[1]) / 2, p.y - img.shape[0] / 2, opacidad)
        return cuadro


class Confeti:
    """Cañonazos de confeti: en cada `disparos` (segundos) salen papelitos desde las esquinas de abajo, suben,
    giran y caen con la gravedad, moviéndose de lado a lado como papel."""

    COLORES = [(60, 200, 255), (160, 80, 255), (255, 255, 255), (255, 210, 60), (80, 230, 140), (255, 120, 60)]  # BGR

    def __init__(self, disparos: list[float], por_disparo: int = 160, semilla: int = 5):
        rng = np.random.default_rng(semilla)
        self.papeles = []
        for d in disparos:
            for lado in (0, 1):
                n = por_disparo // 2
                x0 = np.full(n, -20.0) if lado == 0 else np.full(n, ANCHO + 20.0)
                angulo = rng.uniform(math.radians(55), math.radians(80), n)  # desde la horizontal, hacia adentro
                rapidez = rng.uniform(1900, 3000, n)
                vx = np.cos(angulo) * rapidez * (1 if lado == 0 else -1)
                vy = -np.sin(angulo) * rapidez
                self.papeles.append(dict(t0=d + rng.uniform(0, 0.12, n), x0=x0, y0=np.full(n, ALTO * 0.92), vx=vx, vy=vy,
                                         w=rng.uniform(14, 26, n), h=rng.uniform(8, 14, n), giro=rng.uniform(-9, 9, n),
                                         fase=rng.uniform(0, 6.3, n), color=rng.integers(0, len(self.COLORES), n)))

    def __call__(self, cuadro: np.ndarray, t: float) -> np.ndarray:
        for grupo in self.papeles:
            dt = t - grupo["t0"]
            vivos = dt >= 0
            if not vivos.any():
                continue
            dt = np.where(vivos, dt, 0)
            frenado = 1 - np.exp(-1.6 * dt)  # el aire los frena: la velocidad inicial se apaga y queda la caída
            x = grupo["x0"] + grupo["vx"] / 1.6 * frenado + 60 * np.sin(3 * dt + grupo["fase"]) * (1 - np.exp(-dt))
            y = grupo["y0"] + grupo["vy"] / 1.6 * frenado + 260 * dt ** 1.5
            for i in np.nonzero(vivos & (y < ALTO + 40))[0]:
                a = grupo["giro"][i] * dt[i] + grupo["fase"][i]
                w = grupo["w"][i] * (0.35 + 0.65 * abs(math.cos(a * 0.7)))  # gira en 3D: se ve más angosto
                c, s = math.cos(a), math.sin(a)
                esquinas = [(-w / 2, -grupo["h"][i] / 2), (w / 2, -grupo["h"][i] / 2),
                            (w / 2, grupo["h"][i] / 2), (-w / 2, grupo["h"][i] / 2)]
                puntos = np.array([[x[i] + px * c - py * s, y[i] + px * s + py * c] for px, py in esquinas], np.int32)
                cv2.fillConvexPoly(cuadro, puntos, self.COLORES[grupo["color"][i]], lineType=cv2.LINE_AA)
        return cuadro


def polaroid(ruta: Path, ancho: int, angulo: float) -> np.ndarray:
    """Imagen BGRA de la foto como polaroid: recortada a 4:5 (o 5:4 si es horizontal), marco blanco con el
    borde de abajo más ancho, sombra suave y girada `angulo` grados."""
    from PIL import ImageOps
    foto = ImageOps.exif_transpose(Image.open(ruta)).convert("RGB")
    w, h = foto.size
    proporcion = 4 / 5 if h >= w else 5 / 4
    if w / h > proporcion:
        nuevo = int(h * proporcion)
        foto = foto.crop(((w - nuevo) // 2, 0, (w - nuevo) // 2 + nuevo, h))
    else:
        nuevo = int(w / proporcion)
        foto = foto.crop((0, (h - nuevo) // 2, w, (h - nuevo) // 2 + nuevo))
    foto = foto.resize((ancho, int(ancho / proporcion)), Image.LANCZOS)
    lado, abajo = max(ancho // 26, 12), max(ancho // 7, 40)
    marco = Image.new("RGBA", (ancho + 2 * lado, foto.size[1] + lado + abajo), (250, 250, 247, 255))
    marco.paste(foto, (lado, lado))
    sombra_px = 26
    lienzo = Image.new("RGBA", (marco.size[0] + 4 * sombra_px, marco.size[1] + 4 * sombra_px), (0, 0, 0, 0))
    sombra = Image.new("RGBA", marco.size, (0, 0, 0, 150))
    lienzo.alpha_composite(sombra, (2 * sombra_px + 8, 2 * sombra_px + 14))
    lienzo = lienzo.filter(ImageFilter.GaussianBlur(sombra_px / 2))
    lienzo.alpha_composite(marco, (2 * sombra_px, 2 * sombra_px))
    lienzo = lienzo.rotate(angulo, resample=Image.BICUBIC, expand=True)
    return np.array(lienzo)[:, :, [2, 1, 0, 3]]


@dataclass
class Foto:
    ruta: Path
    inicio: float  # cuándo cae
    x: float  # centro en el cuadro
    y: float
    angulo: float
    ancho: int = 600


class Album:
    """Las fotos caen como polaroids y se van apilando (se ven las últimas `maximo`). El fondo es el cuadro
    del video, muy desenfocado y oscurecido: cambia con cada corte."""

    def __init__(self, fotos: list[Foto], maximo: int = 6, caida: float = 0.3):
        self.fotos, self.maximo, self.caida = sorted(fotos, key=lambda f: f.inicio), maximo, caida
        self.imagenes = [polaroid(f.ruta, f.ancho, f.angulo) for f in self.fotos]

    def __call__(self, cuadro: np.ndarray, t: float) -> np.ndarray:
        chico = cv2.resize(cuadro, (ANCHO // 8, ALTO // 8), interpolation=cv2.INTER_AREA)
        fondo = cv2.resize(cv2.GaussianBlur(chico, (0, 0), 3), (ANCHO, ALTO), interpolation=cv2.INTER_LINEAR)
        cuadro = (fondo.astype(np.float32) * 0.55).astype(np.uint8)
        visibles = [i for i, f in enumerate(self.fotos) if f.inicio <= t][-self.maximo:]
        for i in visibles:
            f, imagen = self.fotos[i], self.imagenes[i]
            avance = min((t - f.inicio) / self.caida, 1.0)
            if avance < 1:  # cae desde más cerca de la cámara, girando un poco, y rebota al asentarse
                escala = 1 + 0.45 * (1 - suave(avance)) - 0.04 * math.sin(math.pi * avance)
                giro = 14 * (1 - suave(avance))
                h, w = imagen.shape[:2]
                m = cv2.getRotationMatrix2D((w / 2, h / 2), giro, escala)
                nw, nh = int(w * escala * 1.15), int(h * escala * 1.15)
                m[0, 2] += (nw - w) / 2
                m[1, 2] += (nh - h) / 2
                img = cv2.warpAffine(imagen, m, (nw, nh), flags=cv2.INTER_LINEAR, borderValue=(0, 0, 0, 0))
                opacidad = min(avance * 3, 1.0)
            else:
                img, opacidad = imagen, 1.0
            pegar(cuadro, img, f.x - img.shape[1] / 2, f.y - img.shape[0] / 2, opacidad)
        return cuadro


# ---------- Mapa ----------

def a_pixel(lon: float, lat: float, zoom: int, tesela: int = 512) -> tuple[float, float]:
    """Coordenadas Web Mercator en píxeles del mundo a ese zoom."""
    escala = tesela * 2 ** zoom
    s = math.sin(math.radians(lat))
    return (lon + 180) / 360 * escala, (0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * escala


def distancia_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    (lon1, lat1), (lon2, lat2) = a, b
    p1, p2 = math.radians(lat1), math.radians(lat2)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


@dataclass
class Parada:
    """Un momento en que aparece el mapa: de `inicio` a `fin`; entre `dibujo[0]` y `dibujo[1]` la ruta
    avanza de `desde` a `hasta` (fracción del recorrido, 0 a 1). `leyenda` va debajo del panel."""
    inicio: float
    fin: float
    desde: float
    hasta: float
    dibujo: tuple[float, float]
    leyenda: str = ""


class Mapa:
    """Panel con el mapa de la ruta. `ruta`: lista de (lon, lat). `lugares`: (lon, lat, nombre, lado),
    lado = 'arriba' | 'abajo' | 'izquierda' | 'derecha'. Las teselas se guardan en `cache`."""

    COLOR = (255, 176, 0)  # naranja del recorrido (RGB)

    def __init__(self, ruta: list[tuple[float, float]], lugares: list[tuple], paradas: list[Parada], cache: Path,
                 x: int = 90, y: int = 230, ancho: int = 900, alto: int = 430, zoom: int = 10,
                 estilo: str = "panel"):
        """estilo: 'panel' (recuadro con el mapa), 'difuminado' (el mapa se desvanece en los bordes, sin
        marco) o 'flotante' (sin mapa de fondo: solo la ruta y los lugares sobre el video)."""
        self.paradas, self.x, self.y, self.ancho, self.alto = paradas, x, y, ancho, alto
        lons, lats = [p[0] for p in ruta], [p[1] for p in ruta]
        (x0, y1), (x1, y0) = a_pixel(min(lons), min(lats), zoom), a_pixel(max(lons), max(lats), zoom)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        escala = min(ancho * 0.84 / (x1 - x0), alto * 0.70 / (y1 - y0))  # px del panel por px del mundo
        ventana = (cx - ancho / escala / 2, cy - alto / escala / 2, cx + ancho / escala / 2, cy + alto / escala / 2)
        if estilo != "flotante":
            fondo = cv2.resize(self._teselas(ventana, zoom, cache), (ancho, alto), interpolation=cv2.INTER_AREA)

        def al_panel(lon, lat):
            px, py = a_pixel(lon, lat, zoom)
            return ((px - ventana[0]) * escala, (py - ventana[1]) * escala)

        self.puntos = [al_panel(lon, lat) for lon, lat in ruta]
        tramos = [distancia_km(a, b) for a, b in zip(ruta, ruta[1:])]
        self.km = np.concatenate([[0], np.cumsum(tramos)])
        self.total_km = float(self.km[-1])

        if estilo == "flotante":  # sin mapa de fondo: solo la ruta, con un halo oscuro para que se vea
            base = Image.new("RGBA", (ancho, alto), (0, 0, 0, 0))
            halo = Image.new("RGBA", base.size, (0, 0, 0, 0))
            ImageDraw.Draw(halo).line(self.puntos, fill=(0, 0, 0, 170), width=16, joint="curve")
            base.alpha_composite(halo.filter(ImageFilter.GaussianBlur(6)))
        else:
            base = Image.fromarray(cv2.cvtColor(fondo, cv2.COLOR_BGR2RGB)).convert("RGBA")
            base = Image.alpha_composite(base, Image.new("RGBA", base.size, (0, 0, 0, 60)))
            if estilo == "panel":
                mascara = Image.new("L", (ancho, alto), 0)
                ImageDraw.Draw(mascara).rounded_rectangle((0, 0, ancho - 1, alto - 1), radius=28, fill=235)
            else:  # "difuminado": el mapa se desvanece hacia los bordes, sin marco
                yy, xx = np.mgrid[0:alto, 0:ancho].astype(np.float32)
                borde = np.minimum(np.minimum(xx, ancho - 1 - xx), np.minimum(yy, alto - 1 - yy))
                mascara = Image.fromarray((215 * np.clip(borde / 70, 0, 1) ** 1.5).astype(np.uint8))
            base.putalpha(mascara)
            if estilo == "panel":
                ImageDraw.Draw(base).rounded_rectangle((1, 1, ancho - 2, alto - 2), radius=28,
                                                       outline=(255, 255, 255, 70), width=2)
        trazo = Image.new("RGBA", base.size, (0, 0, 0, 0))
        ImageDraw.Draw(trazo).line(self.puntos, fill=(255, 255, 255, 150 if estilo == "flotante" else 90),
                                   width=4, joint="curve")
        f = fuente("bahnschrift.ttf", 24, "SemiBold")
        for lon, lat, nombre, lado in lugares:
            px, py = al_panel(lon, lat)
            ImageDraw.Draw(trazo).ellipse((px - 6, py - 6, px + 6, py + 6), fill=(255, 255, 255, 230))
        base = Image.alpha_composite(base, trazo)
        for lon, lat, nombre, lado in lugares:
            px, py = al_panel(lon, lat)
            etiqueta = Image.fromarray(texto(nombre, f, sombra=0.9)[:, :, [2, 1, 0, 3]])
            ew, eh = etiqueta.size
            ex, ey = {"arriba": (px - ew / 2, py - eh - 2), "abajo": (px - ew / 2, py + 2),
                      "izquierda": (px - ew - 4, py - eh / 2), "derecha": (px + 4, py - eh / 2)}[lado]
            base.alpha_composite(etiqueta, (int(min(max(ex, 0), ancho - ew)), int(min(max(ey, 0), alto - eh))))
        credito = "© OpenStreetMap" if estilo == "flotante" else "© OpenStreetMap · © CARTO"
        credito = Image.fromarray(texto(credito, fuente("bahnschrift.ttf", 15), sombra=0.8)[:, :, [2, 1, 0, 3]])
        base.alpha_composite(credito, (ancho - credito.size[0] - 4, alto - credito.size[1] - 2))
        self.base = base
        f_leyenda = fuente("bahnschrift.ttf", 46, "Bold Condensed")
        self.leyendas = {p.leyenda: texto(p.leyenda, f_leyenda, espaciado=6) for p in paradas if p.leyenda}

    @staticmethod
    def _teselas(ventana: tuple, zoom: int, cache: Path) -> np.ndarray:
        cache.mkdir(parents=True, exist_ok=True)
        tx0, ty0 = int(ventana[0] // 512), int(ventana[1] // 512)
        tx1, ty1 = int(ventana[2] // 512), int(ventana[3] // 512)
        filas = []
        for ty in range(ty0, ty1 + 1):
            fila = []
            for tx in range(tx0, tx1 + 1):
                archivo = cache / f"carto_dark_{zoom}_{tx}_{ty}.png"
                if not archivo.exists():
                    pedido = urllib.request.Request(
                        f"https://a.basemaps.cartocdn.com/dark_all/{zoom}/{tx}/{ty}@2x.png",
                        headers={"User-Agent": "cutscripts-personal/1.0"})
                    archivo.write_bytes(urllib.request.urlopen(pedido, timeout=30).read())
                fila.append(cv2.imread(str(archivo), cv2.IMREAD_COLOR))
            filas.append(np.hstack(fila))
        mosaico = np.vstack(filas)
        x0, y0 = int(ventana[0] - tx0 * 512), int(ventana[1] - ty0 * 512)
        return mosaico[y0:y0 + int(ventana[3] - ventana[1]), x0:x0 + int(ventana[2] - ventana[0])]

    def _hasta(self, fraccion: float) -> list[tuple[float, float]]:
        """Los puntos de la ruta hasta esa fracción del recorrido (el último, interpolado)."""
        objetivo = fraccion * self.total_km
        k = int(np.searchsorted(self.km, objetivo))
        if k <= 0:
            return [self.puntos[0]]
        if k >= len(self.puntos):
            return list(self.puntos)
        a, b = self.puntos[k - 1], self.puntos[k]
        r = (objetivo - self.km[k - 1]) / max(self.km[k] - self.km[k - 1], 1e-9)
        return [*self.puntos[:k], (a[0] + (b[0] - a[0]) * r, a[1] + (b[1] - a[1]) * r)]

    def __call__(self, cuadro: np.ndarray, t: float) -> np.ndarray:
        parada = next((p for p in self.paradas if p.inicio <= t < p.fin), None)
        if parada is None:
            return cuadro
        opacidad = suave((t - parada.inicio) / 0.5) * suave((parada.fin - t) / 0.5)
        fraccion = parada.desde + (parada.hasta - parada.desde) * suave(
            (t - parada.dibujo[0]) / max(parada.dibujo[1] - parada.dibujo[0], 1e-6))
        panel = self.base.copy()
        recorrido = self._hasta(fraccion)
        px, py = recorrido[-1]
        latido = (t * 1.6) % 1
        r = 10 + 18 * latido
        brillo = Image.new("RGBA", panel.size, (0, 0, 0, 0))
        if len(recorrido) > 1:
            ImageDraw.Draw(brillo).line(recorrido, fill=(*self.COLOR, 140), width=16, joint="curve")
            brillo = brillo.filter(ImageFilter.GaussianBlur(6))
        anillo = Image.new("RGBA", panel.size, (0, 0, 0, 0))
        ImageDraw.Draw(anillo).ellipse((px - r, py - r, px + r, py + r), outline=(*self.COLOR, int(200 * (1 - latido))), width=3)
        brillo.alpha_composite(anillo)
        dibujo = ImageDraw.Draw(brillo)
        if len(recorrido) > 1:
            dibujo.line(recorrido, fill=(*self.COLOR, 255), width=6, joint="curve")
        dibujo.ellipse((px - 9, py - 9, px + 9, py + 9), fill=(255, 255, 255, 255), outline=(*self.COLOR, 255), width=3)
        panel.alpha_composite(brillo)
        bgra = np.array(panel)[:, :, [2, 1, 0, 3]]
        caida = 20 * (1 - suave((t - parada.inicio) / 0.6))
        pegar(cuadro, bgra, self.x, self.y - caida, opacidad)
        if parada.leyenda:
            leyenda = self.leyendas[parada.leyenda]
            aparece = suave((t - parada.dibujo[1] + 0.2) / 0.5)
            pegar(cuadro, leyenda, (ANCHO - leyenda.shape[1]) / 2, self.y + self.alto + 6 + 20 * (1 - aparece),
                  aparece * suave((parada.fin - t) / 0.5))
        return cuadro


# ---------- Efectos al ritmo ----------

def zoom(cuadro: np.ndarray, factor: float) -> np.ndarray:
    """Acerca la imagen desde el centro (factor > 1), con interpolación suave (sin saltos de píxel)."""
    if abs(factor - 1) < 1e-4:
        return cuadro
    cx, cy = ANCHO / 2, ALTO / 2
    m = np.float32([[factor, 0, (1 - factor) * cx], [0, factor, (1 - factor) * cy]])
    return cv2.warpAffine(cuadro, m, (ANCHO, ALTO), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)


@dataclass
class AlRitmo:
    """Zoom que late en `latidos` (segundos), movimiento lento (Ken Burns) en las tomas de foto y
    destellos blancos en `destellos` (segundos)."""
    latidos: list[float]
    fotos: list[tuple[float, float]] = field(default_factory=list)  # (inicio, fin) de cada toma de foto
    destellos: list[float] = field(default_factory=list)
    fuerza: float = 0.035
    caida: float = 0.18
    ken_burns: float = 0.07
    destello: float = 0.75

    def __call__(self, cuadro: np.ndarray, t: float) -> np.ndarray:
        factor = 1.0
        k = int(np.searchsorted(self.latidos, t, side="right")) - 1
        if k >= 0:
            factor += self.fuerza * math.exp(-(t - self.latidos[k]) / self.caida)
        for n, (inicio, fin) in enumerate(self.fotos):
            if inicio <= t < fin and fin - inicio >= 1.0:
                avance = (t - inicio) / (fin - inicio)
                factor *= 1 + self.ken_burns * (avance if n % 2 == 0 else 1 - avance)
                break
        cuadro = zoom(cuadro, factor)
        for d in self.destellos:
            if 0 <= t - d < 0.6:
                a = self.destello * math.exp(-(t - d) / 0.12)
                cuadro = cv2.addWeighted(cuadro, 1 - a, np.full_like(cuadro, 255), a, 0)
        return cuadro


# ---------- Tiempos del montaje ----------

def golpes(cancion: dict, hasta: int | None = None) -> list[float]:
    """Instante de cada golpe; delega en assemble.tiempo_del_golpe() para no duplicar la cuadrícula."""
    herramientas = str(Path(__file__).parent)
    if herramientas not in sys.path:
        sys.path.insert(0, herramientas)
    import assemble

    total = hasta or len(cancion["golpes"])
    return [assemble.tiempo_del_golpe(cancion, i) for i in range(total)]


def tomas_del_montaje(proyecto: Path, montaje: Path | None = None) -> list[dict]:
    """Inicio y fin (en s del video, redondeados al cuadro como en assemble.py) de cada toma del montaje."""
    herramientas = str(Path(__file__).parent)
    if herramientas not in sys.path:
        sys.path.insert(0, herramientas)
    import json
    import assemble

    tomas, ajustes = assemble.leer_montaje(montaje or proyecto / "cutlist.txt")
    ruta_cancion = proyecto / ajustes["cancion"] if "cancion" in ajustes else proyecto / "work" / "song.json"
    cancion = json.loads(ruta_cancion.read_text(encoding="utf-8"))
    plan = assemble.planificar_cortes(tomas, ajustes, cancion)
    return [
        {
            "archivo": tp.toma.archivo,
            "golpes": tp.toma.golpes,
            "inicio": tp.inicio,
            "fin": tp.fin,
            "foto": tp.foto,
        }
        for tp in plan.tomas
    ]


# ---------- Procesar ----------

def procesar(video: Path, salida: Path, desde: float, hasta: float, pasos: list) -> None:
    """Aplica los `pasos` (funciones (cuadro, t) -> cuadro, en orden) a cada cuadro del tramo
    [desde, hasta) del video, y guarda el resultado con el audio de ese mismo tramo."""
    desde = round(desde * FPS) / FPS
    n = round((hasta - desde) * FPS)
    salida.parent.mkdir(parents=True, exist_ok=True)
    lector = subprocess.Popen(["ffmpeg", "-v", "error", "-ss", f"{desde:.4f}", "-i", str(video), "-frames:v", str(n),
                               "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], stdout=subprocess.PIPE)
    escritor = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{ANCHO}x{ALTO}", "-r", str(FPS),
         "-i", "-", "-ss", f"{desde:.4f}", "-t", f"{n / FPS:.4f}", "-i", str(video), "-map", "0:v", "-map", "1:a",
         "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
         "-shortest", "-movflags", "+faststart", str(salida)], stdin=subprocess.PIPE)
    tamano = ANCHO * ALTO * 3
    for i in range(n):
        datos = lector.stdout.read(tamano)
        if len(datos) < tamano:
            break
        cuadro = np.frombuffer(datos, np.uint8).reshape(ALTO, ANCHO, 3).copy()
        t = desde + i / FPS
        for paso in pasos:
            cuadro = paso(cuadro, t)
        escritor.stdin.write(cuadro.tobytes())
        if i % 60 == 0:
            print(f"\r  {salida.name}: {i}/{n} cuadros", end="", flush=True)
    escritor.stdin.close()
    lector.stdout.close()
    lector.wait()
    if escritor.wait() == 0:
        herramientas = str(Path(__file__).parent)
        if herramientas not in sys.path:
            sys.path.insert(0, herramientas)
        import assemble

        assemble.registrar_version(salida)
    print(f"\r  {salida.name}: listo ({n} cuadros)".ljust(60))
