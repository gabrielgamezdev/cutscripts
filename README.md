# cutscripts

Pipeline CLI de edición automática y semiautomática de video en **Python + FFmpeg** mediante guiones declarativos en texto plano (`orden.txt`, `plan.txt`, `montaje.txt`), con soporte para cortes exactos al fotograma sobre el ritmo de la música, capas animadas y privacidad integrada.

Diseñado para trabajar por línea de comandos con `uv run` y guiones legibles en texto plano (`orden.txt`, `plan.txt`, `montaje.txt`), listo para operarse a mano o junto a un asistente de código siguiendo [AGENTS.md](AGENTS.md).

---

## Características principales

- **Análisis musical (`herramientas/cancion.py`)**: detecta BPM, beats (incluyendo tempo variable), fase de entrada, frases de 16 golpes y curvas de energía con `librosa`.
- **Catálogo visual interactivo (`herramientas/miniaturas.py`)**: genera `trabajo/miniaturas.html` en paralelo con tarjetas numeradas y visor modal para ordenar y revisar cientos de clips/fotos.
- **Propuesta automática (`herramientas/proponer.py`)**: convierte un plan de secciones/frases (`plan.txt`) y un inventario cronológico (`orden.txt`) en un guion de cortes (`montaje.txt`) sin repetir archivos seguidos.
- **Ensamblado exacto al golpe (`herramientas/montar.py`)**:
  - Cortes secos exactos al fotograma acumulado (`planificar_cortes`).
  - Caché de tomas por SHA-1 normalizado (`trabajo/tomas/`) y metadatos `ffprobe` cacheados (`trabajo/probe_cache.json`).
  - Render paralelo con `ThreadPoolExecutor`, exportación final en CPU (`libx264 -preset medium -crf 18`) y modo opcional `--nvenc` para borradores rápidos en GPU con fallback automático a CPU.
  - Mezcla de audio original (`sonido[=N]` con ducking automático de la música y `ambiente=VOL`).
  - Podado seguro de caché (`--podar`, dry-run por defecto; `--aplicar` para limpiar).
- **Privacidad en video (`herramientas/seguir.py` + `herramientas/placas.py`)**: seguimiento de placas o caras en movimiento con OpenCV CSRT y almacén centralizado `trabajo/placas.json` con desenfoque gaussiano.
- **Postproducción y capas (`herramientas/capas.py`)**: títulos animados, palabras al ritmo, confeti, álbum de polaroids, zoom/Ken Burns/destellos (`AlRitmo`) y mapas sobre OpenStreetMap/CARTO + OSRM (`herramientas/ruta.py`).
- **Utilidades adicionales**: transcripción con timestamps por palabra (`herramientas/transcribir.py`, `faster-whisper`) y aceleración de audio con reescalado de `cancion.json` (`herramientas/acelerar.py`).

---

## Requisitos

- **Python 3.12+** (en este repositorio, Python oficial 3.14 configurado en `.python-version` y `uv.toml` para compatibilidad con Windows Smart App Control).
- **[uv](https://docs.astral.sh/uv/)**: las dependencias de cada script se declaran inline con PEP 723 (`# /// script`), sin necesidad de gestionar entornos virtuales manualmente.
- **FFmpeg y FFprobe** disponibles en `PATH`.

---

## Estructura del repositorio

```text
├── AGENTS.md                 # Fuente única de verdad (reglas, DSLs, comandos y privacidad)
├── CLAUDE.md                 # Puntero mínimo a AGENTS.md
├── herramientas/             # Scripts CLI y bibliotecas reutilizables (PEP 723)
├── proyectos/_plantilla/     # Plantilla base para proyectos locales (los proyectos reales están en .gitignore)
├── recursos/                 # Fuentes, logos, música y referencias locales (excluidos en .gitignore)
├── .githooks/                # Hooks pre-commit y commit-msg (barrido de privacidad + Conventional Commits)
└── .github/workflows/ci.yml  # Verificación automática de sintaxis y barrido de privacidad
```

---

## Puesta en marcha

1. Activa los hooks locales de git (barrido de privacidad + Conventional Commits):
   ```bash
   git config core.hookspath .githooks
   ```
2. *(Opcional, recomendado)* Crea `privado/barrido-nombres.txt` (ignorado en `.gitignore`) con nombres propios o lugares que no deben aparecer jamás en commits ni documentación.
3. Crea un proyecto nuevo copiando `proyectos/_plantilla/` a `proyectos/AAAA-MM-DD_mi-proyecto/` (queda ignorado automáticamente en git) y coloca tus medios en `originales/` y tu música en `musica/`.
4. Sigue el flujo de comandos detallado en [AGENTS.md](AGENTS.md).
