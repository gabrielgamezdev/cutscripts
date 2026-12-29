# cutscripts — Guía operativa (AGENTS.md)

Este archivo es la **fuente única de verdad** del repositorio para cualquier agente de IA o persona que trabaje aquí. Habla siempre con el usuario en español.

Aquí se editan videos verticales (rutas en moto, celebraciones y recopilatorios con clips y fotos de varias personas), organizados como un proyecto por carpeta.

---

## 1. Estructura del repositorio

- `proyectos/AAAA-MM-DD_nombre/`: un video por carpeta (la fecha ordena cronológicamente los proyectos).
  - `originales/`: clips y fotos tal como salen de la cámara o teléfono. **Inmutable**.
  - `musica/`: pistas de audio candidatas o definitivas del proyecto.
  - `trabajo/`: archivos intermedios regenerables (`miniaturas.html`, `miniaturas/`, `cancion*.json`, `cancion*.wav`, `probe_cache.json`, `placas.json`, `versiones.json`, `ruta_osrm.json`, `tomas/`, `prueba.mp4`, hojas `seguir_*.jpg`, `letra*.txt`).
  - `exportados/`: videos finales versionados (`<proyecto>_v01.mp4`, `_v02.mp4`…) y variantes (`_corta_v01.mp4`, `_15s_v01.mp4`…).
  - `notas.md`: brief, inventario y bitácora de decisiones por versión.
  - `orden.txt`: orden cronológico de `originales/` por secciones (`# Título`), con notas opcionales (`clip.mp4  # nota`).
  - `plan.txt` *(opcional)*: estructura macro por secciones/frases para `proponer.py`.
  - `montaje*.txt`: guion exacto de tomas y cortes al ritmo para `montar.py`.
  - `experimentos.py` / `efectos.py` *(opcional)*: script del proyecto que aplica capas con `herramientas/capas.py`.
- `proyectos/_plantilla/`: plantilla base a copiar al iniciar un proyecto nuevo.
- `recursos/`: activos compartidos entre proyectos: `fuentes/`, `logos/`, `musica/` y `referencias/` (videos guía de estilo, excluidos de git).
- `herramientas/`: scripts y módulos reutilizables en Python (dependencias declaradas con PEP 723).

---

## 2. Reglas innegociables

1. **`originales/` es inmutable**: nunca modificar, mover ni borrar archivos dentro de `proyectos/*/originales/`, salvo petición explícita del usuario (p. ej. borrar duplicados). Todo resultado va a `trabajo/` o `exportados/`.
2. **Versionado sin sobrescribir**: cada exportado nuevo incrementa el número tomando el **máximo `vNN` existente + 1** (`siguiente_version()` en `herramientas/montar.py`), apoyado en `trabajo/versiones.json` (actualizado automáticamente por `montar.py` y `capas.procesar()`) y en referencias `*_vNN.mp4` de `notas.md` para no reutilizar números si se renombró el último exportado. Nunca sobrescribir un exportado anterior.
3. **Bitácora obligatoria**: antes de editar un proyecto, leer su `notas.md`; registrar ahí las decisiones y el motivo de cada versión.
4. **Git sin medios ni datos personales (repositorio público)**:
   - Todos los proyectos reales (`proyectos/*` salvo `proyectos/_plantilla/`), `privado/`, medios pesados y `recursos/*` están excluidos en `.gitignore`.
   - **Prohibido** versionar en archivos, comentarios, ejemplos o mensajes de commit: nombres propios reales, ubicaciones/coordenadas personales, correos personales, rutas de usuario o trazas de herramientas (`Co-Authored-By` / `Generated with` — barrido:permitido).
   - El barrido `herramientas/barrido_privacidad.py` corre automáticamente en `.githooks/pre-commit`, `.githooks/commit-msg` y CI (GitHub Actions). La lista de nombres propios vive **solo en local** en `privado/barrido-nombres.txt` y jamás se sube.
   - Commits con **Conventional Commits** en español (`feat`, `fix`, `docs`, `chore`, `refactor`, `test`, `perf`, `build`, `ci`, `style`), firmados con la identidad pública del repositorio (`git config user.name` / `user.email`).
5. **Placas de motos y privacidad**: cualquier placa legible en rutas en moto va tapada con **desenfoque** (`trabajo/placas.json` o `tapar=` inline en `montar.py`, nunca pixelado). Revisar todas las tomas antes de entregar, incluidas las que asoman por los bordes.
6. **FPS reales (`avg_frame_rate`)**: usar siempre `avg_frame_rate` y no `r_frame_rate` (Telegram deja `r_frame_rate` en 60/120 en clips que realmente son de 30 fps).

---

## 3. Estilo de edición del usuario

Derivado del video de referencia del usuario (`recursos/referencias/`) y las iteraciones aprobadas:
- **Formato**: vertical **1080×1920** (9:16), **30 fps**, cortes secos exactos al fotograma sobre los golpes de la canción (sin transiciones de disolvencia entre tomas).
- **Ritmo en rutas en moto**: tomas largas (~16 golpes) en carretera/partes tranquilas, cada 8 o 4 golpes en el destino/partes fuertes, y montaje rápido de 2 o 1 golpe por toma cerca del final. Estructura habitual: ida → foto grupal → destino → regreso/cierre.
- **Capas y efectos**:
  - **Sí**: títulos, rótulos, créditos, zoom suave en los cortes y movimiento lento (Ken Burns) en fotos **solo en las partes fuertes** (y destellos puntuales al inicio de frases fuertes). En videos festivos (cumpleaños): palabras al golpe, confeti y opcionalmente álbum de polaroids.
  - **No**: looks de película o videocámara, mapa sobre el video (ni en recuadro ni flotante), zoom/latido a mitad de una toma o Ken Burns en todas las fotos tranquilas.
- **Calidad final vs. borradores**: los exportados finales siempre se codifican en CPU con `libx264 -preset medium -crf 18`. La aceleración GPU (`--nvenc`) es opcional y exclusiva para borradores en `trabajo/`.

---

## 4. Entorno y restricciones de Windows (Smart App Control)

- **Python siempre mediante `uv run`**: no invocar `python` directamente (en este equipo apunta al alias de Microsoft Store).
- **Windows Smart App Control** está activado y **bloquea ejecutables o binarios locales sin firma digital**:
  - `uv.toml` fija `python-preference = "only-system"` y `.python-version` fija `3.14` para usar el intérprete oficial firmado de python.org y evitar los binarios sin firma que descarga `uv`.
  - Si un comando o herramienta nueva falla con `"An Application Control policy has blocked this file"`, la causa es Smart App Control. Evitar introducir binarios compilados localmente sin firma.
- **FFmpeg / FFprobe**: instalados en el sistema (WinGet `Gyan.FFmpeg`).
- **Fuentes tipográficas**: `herramientas/capas.py` busca primero en `recursos/fuentes/` y, si no existe ahí, en `C:/Windows/Fonts`.

---

## 5. Formatos DSL de edición

### `orden.txt`
- `# Título` abre una sección.
- Una línea por archivo relativo a `originales/`, con comentario opcional tras `#`:
  - `clip.mp4  # nota descriptiva`
  - Marcas reconocidas por `proponer.py`: `# no usar` / `# no sirve` (descartado), `# girar=90` o `# girar=-90` (se propaga al montaje).
- En `miniaturas.html`, los archivos con nombre corto tipo `B1`, `B11` conservan su código sin alterar la numeración correlativa existente.

### `plan.txt` (entrada de `proponer.py`)
- Cabecera: `cancion: trabajo/cancion_x.json` y directivas opcionales (`contar_desde_golpe: 0`, `fundido_final: 3`, `fin: SEG`, `desde_golpe: N`).
- Tramos automáticos: `secciones  frases  golpes  [fotos|videos] [repaso]  [# nota]`
  - `secciones`: números de sección de `orden.txt` separados por coma (`8,9`).
  - `frases`: número de frases de 16 golpes (`1`, `0.5`) o golpes sueltos (`7g`).
  - `golpes`: duración de cada toma (`16`, `8`, `4`, `2`, `1`).
- Tomas fijas: cualquier línea con formato de `montaje.txt` (`archivo  golpes  [opciones]`) se conserva tal cual.

### `montaje.txt` (entrada de `montar.py` y `capas.py`)
- Directivas opcionales (`clave: valor`):
  - `cancion: trabajo/cancion_x.json` (por defecto `trabajo/cancion.json`)
  - `contar_desde_golpe: N` (empezar a contar golpes desde `N` en lugar de la primera frase)
  - `desde_golpe: N` (empezar el video y la música a mitad de la canción, p. ej. versiones cortas)
  - `fin: SEG` (terminar antes del silencio final de la canción)
  - `fundido_final: SEG` (fundido a negro + desvanecido de audio en los últimos `SEG` segundos)
  - `placas: trabajo/placas.json` (ruta alternativa al almacén centralizado de tapado de placas)
- Una toma por línea:
  `archivo  golpes|fin  [desde=SEG] [lento] [girar=90|-90] [llenar|fondo] [sonido[=N]] [ambiente=VOL] [tapar=...]  [# nota]`
  - `sonido` / `sonido=N`: oye el audio del clip (todo o sus primeros `N` golpes) bajando la música al 25 %.
  - `ambiente=VOL`: mezcla el audio del clip de fondo sin bajar la música.
  - `tapar=W,H/X,Y` (fijo) o `tapar=W,H/SEG,X,Y/SEG,X,Y/...` (en movimiento, repetible). También se cargan automáticamente las zonas guardadas en `trabajo/placas.json` que coincidan en archivo y ventana temporal (sin duplicar si ya están inline).

---

## 6. Herramientas y comandos (`uv run`)

| Herramienta | Comando | Qué hace |
| :--- | :--- | :--- |
| Miniaturas | `uv run herramientas/miniaturas.py proyectos/<p> [--workers N]` | Genera `trabajo/miniaturas.html` y caché en `trabajo/miniaturas/` y `trabajo/probe_cache.json` (en paralelo). |
| Análisis musical | `uv run herramientas/cancion.py proyectos/<p> [audio] [--fase N] [--salida X.json]` | Detecta BPM, beats, tempo variable, fase, frases de 16 golpes y energía → `trabajo/cancion.json`. |
| Propuesta de montaje | `uv run herramientas/proponer.py proyectos/<p> plan.txt [--salida montaje.txt]` | Convierte `plan.txt` + `orden.txt` en `montaje.txt` cronológico sin repetir archivos seguidos (usa `probe_cache.json`). |
| Ensamblado | `uv run herramientas/montar.py proyectos/<p> [--prueba] [--hasta SEG] [--cancion X.json] [--montaje X.txt] [--salida X.mp4] [--workers N] [--nvenc]` | Corta y une tomas exactas al beat con caché SHA-1 normalizado en `trabajo/tomas/`, aplica `trabajo/placas.json` + `tapar=` inline y mezcla audio. `--nvenc` acelera borradores en GPU con fallback automático a CPU (los exportados finales siempre usan `libx264 -crf 18`). |
| Podado de caché | `uv run herramientas/montar.py proyectos/<p> --podar [--aplicar]` | Lista (dry-run por defecto; borra solo con `--aplicar`) tomas huérfanas, `toma_nvenc_*` y `.tmp.mp4` en `trabajo/tomas/`, protegiendo todos los `montaje*.txt` del proyecto. |
| Seguimiento de placas | `uv run herramientas/seguir.py proyectos/<p> CLIP --desde SEG --hasta SEG --placa "SEG,X,Y,W,H[;...]" [--fija "X,Y,W,H"] [--reemplazar] [--no-guardar]` | Rastrea placas/caras con OpenCV CSRT (o registra zonas fijas), guarda/actualiza `trabajo/placas.json`, imprime `tapar=` y deja `trabajo/seguir_<clip>.jpg` para revisión. |
| Almacén de placas | `uv run herramientas/placas.py proyectos/<p> listar \| importar [montaje.txt]` | Lista las zonas guardadas en `trabajo/placas.json` o importa `tapar=` inline desde un `montaje*.txt`. |
| Transcripción | `uv run herramientas/transcribir.py proyectos/<p> [audio] [--modelo base] [--idioma es] [--salida trabajo/letra.txt] [--json trabajo/letra.json]` | Transcribe letras o voz con `faster-whisper` y timestamps por palabra (`palabra@SEG`), con fallback automático a CPU. |
| Acelerar canción | `uv run herramientas/acelerar.py proyectos/<p> FACTOR [--cancion trabajo/cancion.json] [--salida trabajo/cancion_rapida.json] [--tono]` | Acelera audio (`atempo` o `--tono`) y reescala `duracion`, `bpm`, `golpes`, `frases` y `secciones` en `cancion*.json`. |
| Ruta OSRM | `uv run herramientas/ruta.py proyectos/<p> LON,LAT LON,LAT [...] [--latlon] [--perfil driving] [--salida trabajo/ruta_osrm.json] [--forzar]` | Descarga y cachea la geometría por carretera de OSRM compatible con `capas.Mapa`. |
| Capas (biblioteca) | Importada por scripts del proyecto (`experimentos.py`, `efectos.py`) | Títulos, `Palabras`, `Confeti`, `Album` (polaroids), `AlRitmo` (zoom/Ken Burns/destellos) y `Mapa`. Comparte el cálculo exacto de cortes (`planificar_cortes`) y golpes (`tiempo_del_golpe`) con `montar.py`, y registra exportados en `trabajo/versiones.json`. |
| Metadatos (biblioteca) | `herramientas/medios.py` | Caché thread-safe de `ffprobe` en `trabajo/probe_cache.json` (ruta + tamaño + `mtime_ns`, incluye `tiene_audio`). |
| Barrido de privacidad | `uv run herramientas/barrido_privacidad.py [--todo \| --mensaje ARCHIVO]` | Bloquea datos personales, correos, rutas de usuario y rastros de herramientas antes de cada commit (`.githooks/`) y en CI. |

**Flujo estándar de un proyecto nuevo**: copiar `proyectos/_plantilla/` → `originales/` + `musica/` + `notas.md` → `miniaturas.py` → ordenar en `orden.txt` → `cancion.py` (y `transcribir.py` si manda la letra) → `plan.txt` + `proponer.py` → `montar.py --prueba --nvenc` → revisar placas con `seguir.py` → exportado final con `montar.py` (CPU) y, si aplica, capas con `capas.py`.

**Flujo rápido para comparar canciones**: `cancion.py ... --salida trabajo/cancion_x.json` → `plan_x.txt` → `proponer.py` → `montar.py --salida trabajo/prueba_x.mp4 --nvenc`.

---

## 7. Cómo adaptar este repositorio a otros agentes / CLIs

`AGENTS.md` es el estándar abierto y la fuente única de verdad. Para evitar reglas duplicadas o desincronizadas entre herramientas:
- **Claude Code**: lee `CLAUDE.md`, que actúa como puntero mínimo a `AGENTS.md`.
- **Antigravity / Gemini CLI**: si el cliente busca `GEMINI.md` o reglas en `.agents/` / `.gemini/`, crear un archivo puntero breve (como `CLAUDE.md`) que indique leer `AGENTS.md` antes de operar, sin copiar el contenido.
- **OpenAI Codex / Cursor / Windsurf / otros**: muchos leen `AGENTS.md` directamente; si una herramienta exige otro nombre (p. ej. `.cursorrules`), usar igualmente un archivo delegado que remita a `AGENTS.md`.
- **Regla de mantenimiento**: cualquier cambio de comando, flag, DSL o preferencia del usuario se actualiza **solo en `AGENTS.md`**.

---

## 8. Próximos pasos opcionales

- Optimizar `herramientas/capas.py` (evitar recodificar tramos sin efectos activos y cachear fondos desenfocados en fotos estáticas).
- Evaluar periódicamente `montar.py proyectos/<proyecto> --podar --aplicar` en proyectos largos (previa revisión manual de variantes viejas en `trabajo/tomas/`).
- Empaquetar una plantilla declarativa simple para capas que reduzca el código repetido entre scripts de proyecto.
- Evaluar soporte futuro para clips multipista grabados con OBS.
