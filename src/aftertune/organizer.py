"""Organización de música por género: planificar, confirmar, mover, deshacer.

Flujo seguro por defecto:
1. ``build_plan`` calcula origen → destino sin tocar nada (dry-run).
2. ``organize_folder`` muestra el plan con conteo y pide confirmación
   explícita antes de mover (salvo ``assume_yes=True``, p. ej. ``--yes``).
3. ``apply_plan`` mueve archivo a archivo: un error no aborta el lote y
   cada movimiento queda registrado en un manifiesto JSON que permite
   deshacer con ``undo_manifest`` / ``aftertune --undo <manifiesto>``.

Idempotencia: si el destino calculado es el propio archivo (ya está en
su carpeta de género), no se hace nada; re-ejecutar nunca renombra con
" (1)", " (1) (1)", etc.

Contención: el género se sanitiza en un único punto
(``utils.safe_name``) y el destino final se verifica dentro de la
biblioteca antes de mover.
"""

import json
import re
import shutil
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

try:  # Dependencias opcionales: sin ellas se degrada a reglas/Unknown.
    import requests
except ImportError:  # pragma: no cover
    requests = None

try:
    from mutagen import File
except ImportError:  # pragma: no cover
    File = None

from .utils import safe_name, parse_filename, clean_stem

MANIFEST_DIRNAME = ".aftertune-manifests"


# ---------------------------------------------------------------- género

def genre_from_tags(path: Path) -> str | None:
    """Lee el tag genre del archivo si existe."""
    if File is None:
        return None
    try:
        audio = File(path, easy=True)
        if audio and audio.get("genre"):
            return audio["genre"][0]
    except Exception:
        pass
    return None


def _mb_escape(text: str) -> str:
    """Escapa comillas para la sintaxis de consulta Lucene de MusicBrainz."""
    return str(text).replace("\\", "\\\\").replace('"', '\\"')


def genre_from_musicbrainz(path: Path, email: str) -> str | None:
    """Busca el género en MusicBrainz de forma inteligente.

    Envía título y artista (de los tags o del nombre de archivo) y, si
    está configurado, el email en el User-Agent, como pide MusicBrainz.
    """
    if requests is None:
        return None
    headers = {"User-Agent": f"MusicOrganizer/1.0 ({email or 'user@example.com'})"}
    title, artist = None, None

    if File is not None:
        try:
            audio = File(path, easy=True)
            if audio:
                title = (audio.get("title") or [None])[0]
                artist = (audio.get("artist") or [None])[0]
        except Exception:
            pass

    if not title:
        artist, title = parse_filename(path.stem)

    queries = []
    if artist and title:
        queries.append(f'recording:"{_mb_escape(title)}" AND artist:"{_mb_escape(artist)}"')
    if title:
        queries.append(f'recording:"{_mb_escape(title)}"')
    queries.append(clean_stem(path.stem))

    for query in queries:
        try:
            r = requests.get(
                "https://musicbrainz.org/ws/2/recording",
                params={"query": query, "fmt": "json", "limit": 1},
                headers=headers, timeout=10,
            )
            r.raise_for_status()
            recordings = r.json().get("recordings", [])
            if not recordings:
                continue

            releases = recordings[0].get("releases", [])
            rg_id = None
            if releases:
                rg_id = releases[0].get("release-group", {}).get("id")
            artist_id = recordings[0].get("artist-credit", [{}])[0].get("artist", {}).get("id")

            genre = None
            if rg_id:
                time.sleep(1)
                res = requests.get(f"https://musicbrainz.org/ws/2/release-group/{rg_id}",
                                   params={"inc": "tags", "fmt": "json"},
                                   headers=headers, timeout=10)
                tags = res.json().get("tags", [])
                if tags:
                    genre = max(tags, key=lambda t: t.get("count", 0))["name"].title()

            if not genre and artist_id:
                time.sleep(1)
                res = requests.get(f"https://musicbrainz.org/ws/2/artist/{artist_id}",
                                   params={"inc": "tags", "fmt": "json"},
                                   headers=headers, timeout=10)
                tags = res.json().get("tags", [])
                if tags:
                    genre = max(tags, key=lambda t: t.get("count", 0))["name"].title()

            if genre:
                return genre

        except Exception as e:
            print(f"  ⚠ MusicBrainz ({query[:20]}...): {e}")

        time.sleep(1)  # Respetar límites de la API

    return None


def genre_from_rules(path: Path, cfg: dict) -> str | None:
    """Intenta determinar el género basándose en palabras clave en el título/nombre."""
    t = path.stem.lower()
    if cfg.get("rules"):
        for kw, genre in cfg["rules"].items():
            if kw.lower() in t:
                return genre
    return None


def genre_from_itunes(path: Path) -> str | None:
    """Busca el género en la API de iTunes como fallback.

    Envía artista y título derivados del nombre de archivo.
    """
    if requests is None:
        return None
    artist, title = parse_filename(path.stem)
    term = f"{artist} {title}" if artist else title
    try:
        r = requests.get("https://itunes.apple.com/search",
                         params={"term": term, "media": "music", "limit": 1},
                         timeout=10)
        if r.status_code == 200:
            results = r.json().get("results", [])
            if results:
                return results[0].get("primaryGenreName", "").title() or None
    except Exception:
        pass
    return None


# Familias amplias: los subgéneros muy concretos que devuelven las
# etiquetas de MusicBrainz (Drone, Lowercase, Seapunk, Vaporwave, Skweee…)
# se generalizan a su familia para no crear una carpeta por microgénero.
# El orden importa: lo más específico primero (Drone Metal es Metal,
# no Electronica; Emo Rap es Hip Hop, no Rock).
GENRE_FAMILIES = [
    ("Metal", [
        "drone metal", "death metal", "black metal", "thrash metal",
        "doom metal", "sludge metal", "stoner metal", "power metal",
        "folk metal", "symphonic metal", "progressive metal", "nu metal",
        "metalcore", "deathcore", "grindcore", "djent", "heavy metal",
        "metal",
    ]),
    ("Hip Hop", [
        "emo rap", "cloud rap", "gangsta rap", "conscious hip hop",
        "boom bap", "g-funk", "horrorcore", "mumble rap", "crunk",
        "hyphy", "drill", "trap", "hip hop", "hip-hop", "rap",
    ]),
    ("Reggaeton", [
        "neoperreo", "perreo", "dembow", "reggaeton", "regueton",
        "urbano latino", "latin trap", "trap latino",
    ]),
    ("Electronica", [
        "drone", "lowercase", "seapunk", "vaporwave", "skweee",
        "slushwave", "chillwave", "synthwave", "retrowave", "witch house",
        "ambient", "dark ambient", "idm", "glitch", "noise", "industrial",
        "ebm", "electroacoustic", "musique concrete", "plunderphonics",
        "hauntology", "field recording", "chiptune", "bitpop",
        "future bass", "dubstep", "brostep", "riddim", "drum and bass",
        "drum & bass", "dnb", "jungle", "breakcore", "gabber",
        "hardcore techno", "trance", "psytrance", "goa", "acid house",
        "acid techno", "electro house", "deep house", "tech house",
        "progressive house", "big room", "house", "techno", "minimal",
        "microhouse", "downtempo", "trip hop", "breakbeat", "big beat",
        "uk garage", "garage house", "footwork", "juke", "jersey club",
        "deconstructed club", "darkwave", "coldwave", "minimal wave",
        "italo disco", "nu disco", "disco", "french house", "complextro",
        "moombahton", "baile funk", "electro", "electronic", "electronica",
        "edm", "experimental",
    ]),
    ("Rock", [
        "shoegaze", "post-rock", "math rock", "noise rock", "garage rock",
        "psychedelic rock", "stoner rock", "grunge", "britpop",
        "hardcore punk", "post-punk", "punk rock", "punk", "screamo",
        "emo", "new wave", "gothic rock", "deathrock", "krautrock",
        "space rock", "surf rock", "rockabilly", "indie rock",
        "alternative rock", "classic rock", "hard rock", "pop rock",
        "rock",
    ]),
    ("Pop", [
        "hyperpop", "synthpop", "synth-pop", "electropop", "dance pop",
        "teen pop", "k-pop", "j-pop", "bubblegum", "art pop",
        "chamber pop", "dream pop", "indie pop", "latin pop",
        "alternative pop", "pop",
    ]),
    ("R&B", [
        "neo soul", "new jack swing", "quiet storm", "motown",
        "contemporary r&b", "alternative r&b", "r&b", "soul", "funk",
    ]),
    ("Jazz", [
        "bebop", "hard bop", "free jazz", "smooth jazz", "acid jazz",
        "cool jazz", "modal jazz", "gypsy jazz", "nu jazz", "jazz fusion",
        "big band", "swing", "jazz",
    ]),
    ("Classical", [
        "baroque", "opera", "symphony", "chamber music", "orchestral",
        "contemporary classical", "neoclassical", "minimalism", "classical",
    ]),
    ("Folk", [
        "bluegrass", "americana", "indie folk", "folk rock",
        "singer-songwriter", "alt-country", "honky tonk",
        "outlaw country", "country", "folk",
    ]),
    ("Latin", [
        "merengue", "vallenato", "banda", "corrido", "regional mexicano",
        "mariachi", "tango", "bossa nova", "samba", "mpb", "flamenco",
        "bolero", "latin",
    ]),
    ("Reggae", [
        "dancehall", "roots reggae", "rocksteady", "ska", "dub", "reggae",
    ]),
    ("Blues", [
        "delta blues", "chicago blues", "blues",
    ]),
]


def simplify_genre(genre: str, genre_map: dict) -> str:
    """Generaliza un género concreto a su familia amplia.

    Primero manda el ``genre_map`` del usuario (exacto y por subcadena);
    después, las familias integradas (Drone → Electronica, Vaporwave →
    Electronica, Shoegaze → Rock…). Lo que no encaja en ninguna familia
    se devuelve tal cual.
    """
    if not genre:
        return genre
    g_search = genre.strip()
    if genre_map:
        if g_search in genre_map:
            return genre_map[g_search]
    g_norm = g_search.lower().replace("_", " ").replace("-", " ")
    g_norm = " ".join(g_norm.split())
    # Familias integradas antes que la subcadena del mapa: así
    # "Drone Metal" cae en Metal y no en una regla genérica previa.
    # Coincidencia por palabra completa: "Seapunk" no es Punk y
    # "Minimalism" no es Minimal. Rock/Pop/Classical van antes que
    # Electronica para que "Noise Rock" o "Electropop" caigan bien.
    priority = ["Metal", "Reggaeton", "Hip Hop", "Rock", "Pop",
                "Classical", "Electronica", "R&B", "Jazz", "Folk",
                "Latin", "Reggae", "Blues"]
    families = dict(GENRE_FAMILIES)
    for family in priority:
        for kw in families.get(family, []):
            kw_norm = kw.replace("-", " ")
            if re.search(r"(?<!\w)" + re.escape(kw_norm) + r"(?!\w)", g_norm):
                return family
    if genre_map:
        for specific, generic in genre_map.items():
            if specific.lower() in g_search.lower():
                return generic
    return genre


def detect_genre(path: Path, cfg: dict) -> str:
    """Cadena de detección: tags → reglas → MusicBrainz → iTunes → Unknown.

    Devuelve el género ya simplificado y sanitizado (un único componente
    de ruta seguro).
    """
    unknown_folder = safe_name(cfg.get("unknown_folder", "Unknown"))
    genre_map = cfg.get("genre_map", {})

    genre = genre_from_tags(path)
    source = "tag"
    if not genre:
        genre = genre_from_rules(path, cfg)
        source = "regla local"
    if not genre:
        genre = genre_from_musicbrainz(path, cfg.get("email", ""))
        source = "MusicBrainz"
    if not genre:
        genre = genre_from_itunes(path)
        source = "iTunes"
    if not genre:
        print(f"  → {unknown_folder}")
        return unknown_folder

    print(f"  → ({source}) {genre}")
    simplified = simplify_genre(genre, genre_map)
    if simplified != genre:
        print(f"  ⚡ Simplificado: {genre} → {simplified}")
    return safe_name(simplified)


# ------------------------------------------------------- plan y movimiento

@dataclass
class PlannedMove:
    source: Path
    target: Path
    genre: str

    @property
    def is_noop(self) -> bool:
        """True si el archivo ya está donde le toca (idempotencia)."""
        return _same_path(self.source, self.target)


@dataclass
class OrganizeResult:
    plans: list = field(default_factory=list)
    moved: list = field(default_factory=list)      # list[PlannedMove] realizados
    skipped: list = field(default_factory=list)    # ya en su sitio
    errors: list = field(default_factory=list)     # list[(Path, str)]
    cancelled: bool = False
    dry_run: bool = False
    manifest_path: Path | None = None

    @property
    def exit_code(self) -> int:
        if self.errors:
            return 1
        if self.cancelled:
            return 2
        return 0


def _same_path(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return Path(a).absolute() == Path(b).absolute()


def genre_dir(dest_dir: Path, genre: str) -> Path:
    """Carpeta destino para un género, verificando contención.

    El género se sanitiza aquí (único punto de paso a ruta) y se comprueba
    que el resultado queda dentro de ``dest_dir``; si no, ValueError.
    """
    dest = Path(dest_dir).expanduser().resolve()
    folder = safe_name(genre)
    target_dir = dest / folder
    if target_dir.parent != dest or not target_dir.is_relative_to(dest):
        raise ValueError(f"Género fuera de la biblioteca: {genre!r}")
    return target_dir


def _unique_target(target_dir: Path, filename: str, source: Path,
                   reserved: set | None = None) -> Path:
    """Destino libre para ``filename``; si ya es el propio archivo, él mismo."""
    reserved = reserved or set()
    stem, suffix = Path(filename).stem, Path(filename).suffix
    candidate = target_dir / filename
    i = 0
    while True:
        if _same_path(candidate, source):
            return candidate  # ya está en su sitio: no renombrar consigo mismo
        if not candidate.exists() and candidate not in reserved:
            return candidate
        i += 1
        candidate = target_dir / f"{stem} ({i}){suffix}"


def plan_move(file: Path, genre: str, dest_dir: Path,
              reserved: set | None = None) -> PlannedMove:
    """Calcula origen → destino sin tocar el disco."""
    file = Path(file).expanduser()
    target_dir = genre_dir(dest_dir, genre)
    target = _unique_target(target_dir, file.name, file, reserved)
    return PlannedMove(source=file, target=target, genre=target_dir.name)


def move_file(file: Path, genre: str, dest_dir: Path) -> Path:
    """Mueve un archivo a ``dest_dir/<género>/``. Idempotente y contenido."""
    plan = plan_move(file, genre, dest_dir)
    if plan.is_noop:
        return plan.target
    plan.target.parent.mkdir(parents=True, exist_ok=True)
    # Re-verificar tras crear la carpeta (p. ej. symlink interpuesto).
    dest = Path(dest_dir).expanduser().resolve()
    if not plan.target.parent.resolve().is_relative_to(dest):
        raise ValueError(f"Destino fuera de la biblioteca: {plan.target}")
    shutil.move(str(plan.source), str(plan.target))
    return plan.target


def organize_file(path: Path, dest_dir: Path, cfg: dict) -> str:
    """Obtiene el género y mueve el archivo. Devuelve el género asignado."""
    genre = detect_genre(path, cfg)
    move_file(path, genre, dest_dir)
    return genre


def build_plan(src: Path, dest: Path, cfg: dict, genre_detector=None) -> list:
    """Plan origen → destino para todos los audios bajo ``src`` (sin mover)."""
    src = Path(src).expanduser()
    dest = Path(dest).expanduser()
    extensions = {e.lower() for e in cfg.get("extensions", [".mp3", ".flac"])}
    detect = genre_detector or (lambda p: detect_genre(p, cfg))
    files = sorted(
        (f for f in src.rglob("*") if f.is_file() and f.suffix.lower() in extensions),
        key=lambda f: str(f).lower(),
    )
    plans, reserved = [], set()
    for file in files:
        print(f"  {file.name}")
        plan = plan_move(file, detect(file), dest, reserved)
        reserved.add(plan.target)
        plans.append(plan)
    return plans


def print_plan(plans: list, dest: Path) -> None:
    to_move = [p for p in plans if not p.is_noop]
    already = [p for p in plans if p.is_noop]
    print(f"\n📋 Plan de organización → {Path(dest).expanduser()}")
    for p in to_move:
        print(f"  {p.source}  →  {p.target}")
    for p in already:
        print(f"  = {p.source}  (ya está en su carpeta, sin cambios)")
    print(f"\n  {len(to_move)} archivo(s) a mover, "
          f"{len(already)} ya en su sitio, {len(plans)} en total.")


# ------------------------------------------------------------ manifiesto

def _default_manifest_path(dest: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return Path(dest).expanduser() / MANIFEST_DIRNAME / f"manifest-{stamp}.json"


def _write_manifest(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def apply_plan(plans: list, dest: Path, manifest_path: Path | None = None,
               src: Path | None = None) -> OrganizeResult:
    """Ejecuta el plan archivo a archivo; un error no aborta el lote.

    Cada movimiento realizado se anota en el manifiesto JSON (escrito de
    forma incremental, para que una interrupción no pierda el registro).
    """
    result = OrganizeResult(plans=list(plans))
    manifest_path = Path(manifest_path).expanduser() if manifest_path \
        else _default_manifest_path(dest)
    manifest = {
        "version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "src": str(src) if src else None,
        "dest": str(Path(dest).expanduser()),
        "moves": [],
        "errors": [],
        "undone_at": None,
    }
    manifest_started = False

    def record():
        nonlocal manifest_started
        _write_manifest(manifest_path, manifest)
        manifest_started = True
        result.manifest_path = manifest_path

    for plan in plans:
        if plan.is_noop:
            result.skipped.append(plan)
            continue
        try:
            # El destino pudo ocuparse desde que se hizo el plan.
            target = _unique_target(plan.target.parent, plan.source.name, plan.source)
            if _same_path(target, plan.source):
                result.skipped.append(plan)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            dest_resolved = Path(dest).expanduser().resolve()
            if not target.parent.resolve().is_relative_to(dest_resolved):
                raise ValueError(f"Destino fuera de la biblioteca: {target}")
            shutil.move(str(plan.source), str(target))
            done = PlannedMove(source=plan.source, target=target, genre=plan.genre)
            result.moved.append(done)
            manifest["moves"].append({
                "source": str(done.source), "target": str(done.target),
                "genre": done.genre,
            })
            record()
        except Exception as e:
            result.errors.append((plan.source, str(e)))
            manifest["errors"].append({"source": str(plan.source), "error": str(e)})
            print(f"  ⚠ Error moviendo {plan.source}: {e}")
            if manifest_started:
                record()
    return result


def undo_manifest(manifest_path: Path, dry_run: bool = False,
                  assume_yes: bool = False, confirm=input) -> OrganizeResult:
    """Deshace los movimientos de un manifiesto, en orden inverso.

    Nunca sobrescribe: si el origen original vuelve a estar ocupado, ese
    archivo se registra como error y se sigue con el resto.
    """
    manifest_path = Path(manifest_path).expanduser()
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    moves = list(reversed(data.get("moves", [])))
    plans = [PlannedMove(source=Path(m["target"]), target=Path(m["source"]),
                         genre=m.get("genre", "")) for m in moves]
    result = OrganizeResult(plans=plans, dry_run=dry_run,
                            manifest_path=manifest_path)

    print(f"\n↩ Deshacer {len(plans)} movimiento(s) de {manifest_path}:")
    for p in plans:
        print(f"  {p.source}  →  {p.target}")
    if dry_run:
        print("\n  (dry-run: no se ha movido nada)")
        return result
    if plans and not assume_yes:
        answer = confirm(f"  ¿Restaurar {len(plans)} archivo(s)? [s/N]: ").strip().lower()
        if answer not in ("s", "si", "sí", "y", "yes"):
            print("  Cancelado: no se ha movido nada.")
            result.cancelled = True
            return result

    undone = []
    for plan in plans:
        try:
            if not plan.source.exists():
                raise FileNotFoundError("ya no existe en el destino")
            if plan.target.exists():
                raise FileExistsError("el origen original está ocupado; no sobrescribo")
            plan.target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(plan.source), str(plan.target))
            result.moved.append(plan)
            undone.append({"source": str(plan.target), "target": str(plan.source)})
        except Exception as e:
            result.errors.append((plan.source, str(e)))
            print(f"  ⚠ Error restaurando {plan.source}: {e}")

    if undone:
        data.setdefault("undone_moves", []).extend(undone)
        if not result.errors:
            data["undone_at"] = datetime.now(timezone.utc).isoformat()
        _write_manifest(manifest_path, data)
    print(f"\n  Restaurados: {len(result.moved)} · Errores: {len(result.errors)}")
    return result


# ------------------------------------------------------------- organizar

def organize_folder(src: Path, dest: Path, cfg: dict, dry_run: bool = False,
                    assume_yes: bool = False, confirm=input,
                    manifest_path: Path | None = None,
                    genre_detector=None) -> OrganizeResult:
    """Organiza una carpeta con vista previa y confirmación por defecto.

    Sin ``assume_yes`` siempre se muestra el plan origen → destino con el
    conteo y se pide confirmación explícita; con ``dry_run`` solo se
    muestra el plan y no se mueve nada. Devuelve un ``OrganizeResult``
    cuyo ``exit_code`` refleja errores/cancelación.
    """
    src = Path(src).expanduser()
    dest = Path(dest).expanduser()
    result = OrganizeResult(dry_run=dry_run)

    if not src.is_dir():
        print(f"  ⚠ La carpeta no existe: {src}")
        result.errors.append((src, "la carpeta no existe"))
        return result

    print(f"\n🔍 Analizando {src} (sin mover nada todavía)...")
    try:
        plans = build_plan(src, dest, cfg, genre_detector=genre_detector)
    except Exception as e:
        print(f"  ⚠ Error preparando el plan: {e}")
        result.errors.append((src, str(e)))
        return result
    result.plans = plans

    if not plans:
        print("No se encontraron archivos de audio.")
        return result

    print_plan(plans, dest)
    to_move = [p for p in plans if not p.is_noop]
    result.skipped = [p for p in plans if p.is_noop]

    if dry_run:
        print("  (dry-run: no se ha movido nada. "
              "Repite sin --dry-run y confirma, o usa --yes, para aplicar.)")
        return result
    if not to_move:
        print("  Nada que mover: todo está ya en su carpeta.")
        return result
    if not assume_yes:
        answer = confirm(
            f"\n  ⚠ Organizar MUEVE (no copia) {len(to_move)} archivo(s). "
            "¿Continuar? [s/N]: ").strip().lower()
        if answer not in ("s", "si", "sí", "y", "yes"):
            print("  Cancelado: no se ha movido nada.")
            result.cancelled = True
            return result

    applied = apply_plan(plans, dest, manifest_path=manifest_path, src=src)
    applied.dry_run = False
    _print_summary(applied)
    return applied


def _print_summary(result: OrganizeResult) -> None:
    stats = {}
    for p in result.moved:
        stats[p.genre] = stats.get(p.genre, 0) + 1
    print("\n" + "═" * 30)
    print("      REPORTE DE ORGANIZACIÓN")
    print("═" * 30)
    for genre in sorted(stats):
        count = stats[genre]
        print(f"  {genre:15}{count:>3} archivo{'s' if count > 1 else ''}")
    print("═" * 30)
    print(f"  Movidos: {len(result.moved)} · Ya en su sitio: {len(result.skipped)}"
          f" · Errores: {len(result.errors)}")
    if result.errors:
        print("  ⚠ Hubo errores; revisa los mensajes anteriores.")
    if result.manifest_path:
        print(f"  Manifiesto: {result.manifest_path}")
        print(f"  Para deshacer: aftertune --undo \"{result.manifest_path}\"")
    print()

    # Si es Termux, notificar al escáner de medios en segundo plano
    try:
        from .config import IS_TERMUX
        if IS_TERMUX and result.moved:
            import subprocess
            dest = result.moved[0].target.parent.parent
            subprocess.Popen(["termux-media-scan", str(dest)],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass
