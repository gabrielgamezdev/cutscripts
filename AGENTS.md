# cutscripts — Guía operativa (AGENTS.md)

Este archivo es la **fuente única de verdad** del repositorio para cualquier agente de IA o persona que trabaje aquí. Habla siempre con el usuario en español.

Aquí se editan videos verticales (rutas en moto, celebraciones y recopilatorios con clips y fotos de varias personas), organizados como un proyecto por carpeta.

---

## 1. Estructura del repositorio

- `projects/AAAA-MM-DD_nombre/`: un video por carpeta (la fecha ordena cronológicamente los proyectos).
  - `originals/`: clips y fotos tal como salen de la cámara o teléfono. **Inmutable**.
  - `music/`: pistas de audio candidatas o definitivas del proyecto.
  - `work/`: archivos intermedios regenerables (`thumbnails.html`, `thumbnails/`, `song*.json`, `song*.wav`, `probe_cache.json`, `plates.json`, `versions.json`, `route_osrm.json`, `clips/`, `preview.mp4`, hojas `track_*.jpg`, `lyrics*.txt`).
  - `exports/`: videos finales versionados (`<proyecto>_v01.mp4`, `_v02.mp4`…) y variantes (`_corta_v01.mp4`, `_15s_v01.mp4`…).
  - `notes.md`: brief, inventario y bitácora de decisiones por versión.
  - `order.txt`: orden cronológico de `originals/` por secciones (`# Título`), con notas opcionales (`clip.mp4  # nota`).
  - `plan.txt` *(opcional)*: estructura macro por secciones/frases para `propose.py`.
  - `cutlist*.txt`: guion exacto de tomas y cortes al ritmo para `assemble.py`.
  - `experimentos.py` / `efectos.py` *(opcional)*: script del proyecto que aplica capas con `tools/layers.py`.
- `projects/_template/`: plantilla base a copiar al iniciar un proyecto nuevo.
- `assets/`: activos compartidos entre proyectos: `fonts/`, `logos/`, `music/` y `references/` (videos guía de estilo, excluidos de git).
- `tools/`: scripts y módulos reutilizables en Python (dependencias declaradas con PEP 723).

---

## 2. Reglas innegociables

1. **`originals/` es inmutable**: nunca modificar, mover ni borrar archivos dentro de `projects/*/originals/`, salvo petición explícita del usuario (p. ej. borrar duplicados). Todo resultado va a `work/` o `exports/`.
2. **Versionado sin sobrescribir**: cada exportado nuevo incrementa el número tomando el **máximo `vNN` existente + 1** (`siguiente_version()` en `tools/assemble.py`), apoyado en `work/versions.json` (actualizado automáticamente por `assemble.py` y `layers.procesar()`) y en referencias `*_vNN.mp4` de `notes.md` para no reutilizar números si se renombró el último exportado. Nunca sobrescribir un exportado anterior.
3. **Bitácora obligatoria**: antes de editar un proyecto, leer su `notes.md`; registrar ahí las decisiones y el motivo de cada versión.
4. **Git sin medios ni datos personales (repositorio público)**:
   - Todos los proyectos reales (`projects/*` salvo `projects/_template/`), `private/`, medios pesados y `assets/*` están excluidos en `.gitignore`.
   - **Prohibido** versionar en archivos, comentarios, ejemplos o mensajes de commit: nombres propios reales, ubicaciones/coordenadas personales, correos personales, rutas de usuario o trazas de herramientas (`Co-Authored-By` / `Generated with` — barrido:permitido).
   - El barrido `tools/privacy_scan.py` corre automáticamente en `.githooks/pre-commit`, `.githooks/commit-msg` y CI (GitHub Actions). La lista de nombres propios vive **solo en local** en `private/privacy-names.txt` y jamás se sube.
   - Commits con **Conventional Commits** en español (`feat`, `fix`, `docs`, `chore`, `refactor`, `test`, `perf`, `build`, `ci`, `style`), firmados con la identidad pública del repositorio (`git config user.name` / `user.email`).
5. **Placas de motos y privacidad**: cualquier placa legible en rutas en moto va tapada con **desenfoque** (`work/plates.json` o `tapar=` inline en `assemble.py`, nunca pixelado). Revisar todas las tomas antes de entregar, incluidas las que asoman por los bordes.
6. **FPS reales (`avg_frame_rate`)**: usar siempre `avg_frame_rate` y no `r_frame_rate` (Telegram deja `r_frame_rate` en 60/120 en clips que realmente son de 30 fps).

---

## 3. Estilo de edición del usuario

Derivado del video de referencia del usuario (`assets/references/`) y las iteraciones aprobadas:
- **Formato**: vertical **1080×1920** (9:16), **30 fps**, cortes secos exactos al fotograma sobre los golpes de la canción (sin transiciones de disolvencia entre tomas).
- **Ritmo en rutas en moto**: tomas largas (~16 golpes) en carretera/partes tranquilas, cada 8 o 4 golpes en el destino/partes fuertes, y montaje rápido de 2 o 1 golpe por toma cerca del final. Estructura habitual: ida → foto grupal → destino → regreso/cierre.
- **Capas y efectos**:
  - **Sí**: títulos, rótulos, créditos, zoom suave en los cortes y movimiento lento (Ken Burns) en fotos **solo en las partes fuertes** (y destellos puntuales al inicio de frases fuertes). En videos festivos (cumpleaños): palabras al golpe, confeti y opcionalmente álbum de polaroids.
  - **No**: looks de película o videocámara, mapa sobre el video (ni en recuadro ni flotante), zoom/latido a mitad de una toma o Ken Burns en todas las fotos tranquilas.
- **Calidad final vs. borradores**: los exportados finales siempre se codifican en CPU con `libx264 -preset medium -crf 18`. La aceleración GPU (`--nvenc`) es opcional y exclusiva para borradores en `work/`.

---

## 4. Entorno y restricciones de Windows (Smart App Control)

- **Python siempre mediante `uv run`**: no invocar `python` directamente (en este equipo apunta al alias de Microsoft Store).
- **Windows Smart App Control** está activado y **bloquea ejecutables o binarios locales sin firma digital**:
  - `uv.toml` fija `python-preference = "only-system"` y `.python-version` fija `3.14` para usar el intérprete oficial firmado de python.org y evitar los binarios sin firma que descarga `uv`.
  - Si un comando o herramienta nueva falla con `"An Application Control policy has blocked this file"`, la causa es Smart App Control. Evitar introducir binarios compilados localmente sin firma.
- **FFmpeg / FFprobe**: instalados en el sistema (WinGet `Gyan.FFmpeg`).
- **Fuentes tipográficas**: `tools/layers.py` busca primero en `assets/fonts/` y, si no existe ahí, en `C:/Windows/Fonts`.

---

## 5. Formatos DSL de edición

### `order.txt`
- `# Título` abre una sección.
- Una línea por archivo relativo a `originals/`, con comentario opcional tras `#`:
  - `clip.mp4  # nota descriptiva`
  - Marcas reconocidas por `propose.py`: `# no usar` / `# no sirve` (descartado), `# girar=90` o `# girar=-90` (se propaga al montaje).
- En `thumbnails.html`, los archivos con nombre corto tipo `B1`, `B11` conservan su código sin alterar la numeración correlativa existente.

### `plan.txt` (entrada de `propose.py`)
- Cabecera: `cancion: work/song_x.json` y directivas opcionales (`contar_desde_golpe: 0`, `fundido_final: 3`, `fin: SEG`, `desde_golpe: N`).
- Tramos automáticos: `secciones  frases  golpes  [fotos|videos] [repaso]  [# nota]`
  - `secciones`: números de sección de `order.txt` separados por coma (`8,9`).
  - `frases`: número de frases de 16 golpes (`1`, `0.5`) o golpes sueltos (`7g`).
  - `golpes`: duración de cada toma (`16`, `8`, `4`, `2`, `1`).
- Tomas fijas: cualquier línea con formato de `cutlist.txt` (`archivo  golpes  [opciones]`) se conserva tal cual.

### `cutlist.txt` (entrada de `assemble.py` y `layers.py`)
- Directivas opcionales (`clave: valor`):
  - `cancion: work/song_x.json` (por defecto `work/song.json`)
  - `contar_desde_golpe: N` (empezar a contar golpes desde `N` en lugar de la primera frase)
  - `desde_golpe: N` (empezar el video y la música a mitad de la canción, p. ej. versiones cortas)
  - `fin: SEG` (terminar antes del silencio final de la canción)
  - `fundido_final: SEG` (fundido a negro + desvanecido de audio en los últimos `SEG` segundos)
  - `placas: work/plates.json` (ruta alternativa al almacén centralizado de tapado de placas)
- Una toma por línea:
  `archivo  golpes|fin  [desde=SEG] [lento] [girar=90|-90] [llenar|fondo] [sonido[=N]] [ambiente=VOL] [tapar=...]  [# nota]`
  - `sonido` / `sonido=N`: oye el audio del clip (todo o sus primeros `N` golpes) bajando la música al 25 %.
  - `ambiente=VOL`: mezcla el audio del clip de fondo sin bajar la música.
  - `tapar=W,H/X,Y` (fijo) o `tapar=W,H/SEG,X,Y/SEG,X,Y/...` (en movimiento, repetible). También se cargan automáticamente las zonas guardadas en `work/plates.json` que coincidan en archivo y ventana temporal (sin duplicar si ya están inline).

---

## 6. Herramientas y comandos (`uv run`)

| Herramienta | Comando | Qué hace |
| :--- | :--- | :--- |
| Miniaturas | `uv run tools/thumbnails.py projects/<p> [--workers N]` | Genera `work/thumbnails.html` y caché en `work/thumbnails/` y `work/probe_cache.json` (en paralelo). |
| Análisis musical | `uv run tools/beats.py projects/<p> [audio] [--fase N] [--salida X.json]` | Detecta BPM, beats, tempo variable, fase, frases de 16 golpes y energía → `work/song.json`. |
| Propuesta de montaje | `uv run tools/propose.py projects/<p> plan.txt [--salida cutlist.txt]` | Convierte `plan.txt` + `order.txt` en `cutlist.txt` cronológico sin repetir archivos seguidos (usa `probe_cache.json`). |
| Ensamblado | `uv run tools/assemble.py projects/<p> [--prueba] [--hasta SEG] [--cancion X.json] [--montaje X.txt] [--salida X.mp4] [--workers N] [--nvenc]` | Corta y une tomas exactas al beat con caché SHA-1 normalizado en `work/clips/`, aplica `work/plates.json` + `tapar=` inline y mezcla audio. `--nvenc` acelera borradores en GPU con fallback automático a CPU (los exportados finales siempre usan `libx264 -crf 18`). |
| Podado de caché | `uv run tools/assemble.py projects/<p> --podar [--aplicar]` | Lista (dry-run por defecto; borra solo con `--aplicar`) tomas huérfanas, `clip_nvenc_*` y `.tmp.mp4` en `work/clips/`, protegiendo todos los `cutlist*.txt` del proyecto. |
| Seguimiento de placas | `uv run tools/track.py projects/<p> CLIP --desde SEG --hasta SEG --placa "SEG,X,Y,W,H[;...]" [--fija "X,Y,W,H"] [--reemplazar] [--no-guardar]` | Rastrea placas/caras con OpenCV CSRT (o registra zonas fijas), guarda/actualiza `work/plates.json`, imprime `tapar=` y deja `work/track_<clip>.jpg` para revisión. |
| Almacén de placas | `uv run tools/plates.py projects/<p> listar \| importar [cutlist.txt]` | Lista las zonas guardadas en `work/plates.json` o importa `tapar=` inline desde un `cutlist*.txt`. |
| Transcripción | `uv run tools/transcribe.py projects/<p> [audio] [--modelo base] [--idioma es] [--salida work/lyrics.txt] [--json work/lyrics.json]` | Transcribe letras o voz con `faster-whisper` y timestamps por palabra (`palabra@SEG`), con fallback automático a CPU. |
| Acelerar canción | `uv run tools/speed.py projects/<p> FACTOR [--cancion work/song.json] [--salida work/song_fast.json] [--tono]` | Acelera audio (`atempo` o `--tono`) y reescala `duracion`, `bpm`, `golpes`, `frases` y `secciones` en `song*.json`. |
| Ruta OSRM | `uv run tools/route.py projects/<p> LON,LAT LON,LAT [...] [--latlon] [--perfil driving] [--salida work/route_osrm.json] [--forzar]` | Descarga y cachea la geometría por carretera de OSRM compatible con `layers.Mapa`. |
| Capas (biblioteca) | Importada por scripts del proyecto (`experimentos.py`, `efectos.py`) | Títulos, `Palabras`, `Confeti`, `Album` (polaroids), `AlRitmo` (zoom/Ken Burns/destellos) y `Mapa`. Comparte el cálculo exacto de cortes (`planificar_cortes`) y golpes (`tiempo_del_golpe`) con `assemble.py`, y registra exportados en `work/versions.json`. |
| Metadatos (biblioteca) | `tools/media.py` | Caché thread-safe de `ffprobe` en `work/probe_cache.json` (ruta + tamaño + `mtime_ns`, incluye `tiene_audio`). |
| Barrido de privacidad | `uv run tools/privacy_scan.py [--todo \| --mensaje ARCHIVO]` | Bloquea datos personales, correos, rutas de usuario y rastros de herramientas antes de cada commit (`.githooks/`) y en CI. |

**Flujo estándar de un proyecto nuevo**: copiar `projects/_template/` → `originals/` + `music/` + `notes.md` → `thumbnails.py` → ordenar en `order.txt` → `beats.py` (y `transcribe.py` si manda la letra) → `plan.txt` + `propose.py` → `assemble.py --prueba --nvenc` → revisar placas con `track.py` → exportado final con `assemble.py` (CPU) y, si aplica, capas con `layers.py`.

**Flujo rápido para comparar canciones**: `beats.py ... --salida work/song_x.json` → `plan_x.txt` → `propose.py` → `assemble.py --salida work/preview_x.mp4 --nvenc`.

---

## 7. Cómo adaptar este repositorio a otros agentes / CLIs

`AGENTS.md` es el estándar abierto y la fuente única de verdad. Para evitar reglas duplicadas o desincronizadas entre herramientas:
- **Claude Code**: lee `CLAUDE.md`, que actúa como puntero mínimo a `AGENTS.md`.
- **Antigravity / Gemini CLI**: si el cliente busca `GEMINI.md` o reglas en `.agents/` / `.gemini/`, crear un archivo puntero breve (como `CLAUDE.md`) que indique leer `AGENTS.md` antes de operar, sin copiar el contenido.
- **OpenAI Codex / Cursor / Windsurf / otros**: muchos leen `AGENTS.md` directamente; si una herramienta exige otro nombre (p. ej. `.cursorrules`), usar igualmente un archivo delegado que remita a `AGENTS.md`.
- **Regla de mantenimiento**: cualquier cambio de comando, flag, DSL o preferencia del usuario se actualiza **solo en `AGENTS.md`**.

---

## 8. Próximos pasos opcionales

- Optimizar `tools/layers.py` (evitar recodificar tramos sin efectos activos y cachear fondos desenfocados en fotos estáticas).
- Evaluar periódicamente `assemble.py projects/<proyecto> --podar --aplicar` en proyectos largos (previa revisión manual de variantes viejas en `work/clips/`).
- Empaquetar una plantilla declarativa simple para capas que reduzca el código repetido entre scripts de proyecto.
- Evaluar soporte futuro para clips multipista grabados con OBS.
