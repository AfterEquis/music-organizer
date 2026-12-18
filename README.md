# 🎵 AfterTune

> Descarga canciones desde YouTube y organiza tu biblioteca por género,
> con vista previa, confirmación y opción de deshacer.

![Python](https://img.shields.io/badge/Python-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Linux](https://img.shields.io/badge/Linux-FCC624?style=for-the-badge&logo=linux&logoColor=black)
![Windows](https://img.shields.io/badge/Windows-0078D6?style=for-the-badge&logo=windows&logoColor=white)
![Termux](https://img.shields.io/badge/Termux-000000?style=for-the-badge&logo=android&logoColor=white)
![yt-dlp](https://img.shields.io/badge/yt--dlp-FF0000?style=for-the-badge&logo=youtube&logoColor=white)

---

## ¿Qué hace?

- 🔍 **Búsqueda con filtros:** penaliza reacciones, covers y karaokes para
  acercarte a la versión oficial (no es infalible: revisa el resultado).
- 🌍 **Detección de género:** tags del archivo → reglas locales →
  MusicBrainz → iTunes → `Unknown/`. Es una estimación, no una garantía.
- 🎸 **Organización por género:** subcarpetas `Rock/`, `Pop/`, `Reggaeton/`…
- 💾 **USB con elección:** si detecta dispositivos USB te pregunta cuál usar;
  nunca elige el primero en silencio.
- 🌐 **Multiplataforma:** Linux, Windows, macOS y Termux.

## ⚠ Organizar MUEVE archivos (no copia)

La operación de organizar **mueve** los audios encontrados (recursivamente)
a `destino/<Género>/`, aplanando la estructura Artista/Álbum que hubiera.
Por eso el flujo es:

1. **Vista previa (dry-run):** se muestra el plan completo
   `origen → destino` con el conteo. No se toca nada.
2. **Confirmación explícita:** solo se mueve si respondes que sí
   (o si pasas `--yes` en modo script).
3. **Manifiesto + deshacer:** cada movimiento queda registrado en
   `destino/.aftertune-manifests/manifest-<fecha>.json` y se puede
   revertir con `aftertune --undo <manifiesto>`.
4. **Idempotente:** re-ejecutar sobre una biblioteca ya organizada no
   renombra nada; un archivo que ya está en su carpeta se queda quieto.
   Si hay colisión real con otro archivo, se usa `nombre (1).mp3`, etc.
5. **Errores por archivo:** si uno falla, el resto sigue y el resumen
   final dice cuántos se movieron, cuántos ya estaban y cuántos fallaron
   (el código de salida es distinto de 0 si hubo errores o cancelación).

Aun así: **haz copia de seguridad** antes de organizar una biblioteca
grande por primera vez, y prueba antes con `--dry-run`.

## Qué datos salen a internet

Solo cuando hace falta detectar el género y las fuentes locales no bastan:

- **MusicBrainz** (`musicbrainz.org`): título y artista (de los tags o del
  nombre de archivo). Si configuras un email, viaja en el `User-Agent`,
  como pide su API; si no, se envía un placeholder.
- **iTunes Search API** (`itunes.apple.com`): artista y título derivados
  del nombre de archivo.
- **YouTube** (vía yt-dlp): la búsqueda/descarga que pidas.

No se envía el contenido de tus archivos ni tu biblioteca.

## Nota legal sobre YouTube

Descargar contenido de YouTube puede contravenir sus Términos de Servicio
y, según el caso, los derechos de autor. Usa esta herramienta solo con
contenido sobre el que tengas derechos o permiso (tu propio contenido,
licencias libres, dominio público…). Eres responsable del uso que hagas.

## Uso

### Lanzador (Linux/macOS/Termux y Windows)

```bash
./aftertune.sh        # o aftertune.bat en Windows
```

El lanzador trabaja en su propia carpeta (crea ahí su `.venv`), instala
las dependencias Python del proyecto y arranca el menú. Si falta un
paquete del sistema (Python, ffmpeg…), **pregunta antes** de instalar
nada con `sudo`; nunca lo hace en silencio.

### Manual

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e .
aftertune                          # menú interactivo
# o, sin instalar:  PYTHONPATH=src python3 -m aftertune
```

Necesitas además `ffmpeg` en el sistema para descargar/convertir audio.
AfterTune no lo instala por ti: si falta, te dice el comando manual.

### Línea de comandos (automatizable)

```bash
aftertune --organize ~/Music --dry-run     # solo el plan, no mueve nada
aftertune --organize ~/Music               # plan + confirmación
aftertune --organize ~/Music --yes         # plan + aplicar (scripts)
aftertune --organize ~/Descargas --dest ~/Music --yes
aftertune --undo ~/Music/.aftertune-manifests/manifest-20261217-120000.json
```

Códigos de salida: `0` todo bien · `1` hubo errores · `2` cancelado o
sin confirmación posible.

## Cómo funciona por dentro

```
Nombre/URL
    │
    ▼
Búsqueda YouTube (yt-dlp)
    │  filtra reacciones, covers, karaokes
    ▼
Descarga en temp (webm → mp3/flac/m4a, requiere ffmpeg)
    │
    ▼
Detección de género
    │  1. Tags del archivo
    │  2. Reglas de palabras clave (local)
    │  3. MusicBrainz API (álbum → artista)
    │  4. iTunes Search API (fallback)
    │  5. Unknown/
    ▼
Plan origen → destino + confirmación
    │
    ▼
Mover a Destino/[Género]/canción.mp3  +  manifiesto JSON (deshacer)
```

## Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Solo biblioteca estándar y archivos de juguete en directorios temporales:
sin red y sin descargas.

## Problemas frecuentes

**`ModuleNotFoundError: mutagen`**
```bash
pip install mutagen requests yt-dlp
```
(Sin mutagen/requests la app arranca igual, pero la detección de género
se limita a reglas locales; sin yt-dlp no se puede descargar.)

**`pip: Unknown command` en fish**
```bash
python3 -m pip install -r requirements.txt
```

## Licencia

MIT — ver [LICENSE](LICENSE).

## Por [AfterEquis](https://github.com/AfterEquis)
