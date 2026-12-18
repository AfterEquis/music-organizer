import json
import os
import shutil
import sys
from pathlib import Path

CONFIG_FILE = Path(__file__).parent / "config.json"

IS_TERMUX = "com.termux" in str(Path.home())


def _default_music_dir() -> str:
    if IS_TERMUX:
        storage = Path.home() / "storage" / "music"
        if storage.exists():
            return str(storage)
        # storage no inicializado, usar home como fallback
        return str(Path.home() / "Music")
    if sys.platform == "win32":
        return str(Path.home() / "Music")
    
    # 1. Intentar variable de entorno XDG_MUSIC_DIR
    xdg = os.environ.get("XDG_MUSIC_DIR")
    if xdg:
        return os.path.expanduser(os.path.expandvars(xdg))
        
    # 2. Intentar ejecutar xdg-user-dir (estándar en Linux)
    try:
        import subprocess
        r = subprocess.run(["xdg-user-dir", "MUSIC"], capture_output=True, text=True, check=True)
        path = r.stdout.strip()
        if path and os.path.exists(path):
            return path
    except Exception:
        pass

    # 3. Intentar parsear ~/.config/user-dirs.dirs directamente
    try:
        user_dirs = Path.home() / ".config" / "user-dirs.dirs"
        if user_dirs.exists():
            with open(user_dirs, "r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("XDG_MUSIC_DIR="):
                        val = line.split("=")[1].strip().strip('"')
                        val = val.replace("$HOME", str(Path.home()))
                        val = os.path.expandvars(val)
                        if os.path.exists(val):
                            return val
    except Exception:
        pass

    # 4. Comprobar carpetas traducidas comunes si no se encontró lo anterior
    for name in ["Music", "Música", "Musique", "Musik"]:
        p = Path.home() / name
        if p.exists():
            return str(p)

    return str(Path.home() / "Music")


DEFAULTS = {
    "music_dir":      _default_music_dir(),
    "email":          "",
    "extensions":     [".mp3", ".flac", ".ogg", ".m4a", ".wav"],
    "unknown_folder": "Unknown",
    "rules": {
        "bachata": "Bachata",
        "salsa": "Salsa",
        "techno": "Techno",
        "phonk": "Phonk",
        "lofi": "Lofi",
        "remix": "Remix"
    },
    "genre_map": {
        "Urbano Latino": "Reggaeton",
        "Latin Trap": "Reggaeton",
        "Trap Latino": "Reggaeton",
        "Urban": "Reggaeton",
        "Dembow": "Reggaeton",
        "Hip-Hop_Rap": "Hip Hop",
        "Chopped And Screwed": "Hip Hop",
        "Rap": "Hip Hop",
        "Emo Rap": "Hip Hop",
        "Pop Rap": "Hip Hop",
        "Alternative Pop": "Pop",
        "Latin Pop": "Pop",
        "Pop Rock": "Pop",
        "Indie Pop": "Pop",
        "2020S": "Pop",
        "Electronic": "Electronica",
        "Electro": "Electronica",
        "House": "Electronica",
        "Deep House": "Electronica",
        "Big Room House": "Electronica",
        "Electro House": "Electronica",
        "Dubstep": "Electronica",
        "Ambient": "Electronica",
        "Breakbeat": "Electronica",
        "Breaks": "Electronica",
        "Slushwave": "Electronica",
        "Techno": "Electronica",
        "Edm": "Electronica",
        "Hard Rock": "Rock",
        "Indie Rock": "Rock",
        "Classic Rock": "Rock",
        "Punk Rock": "Rock",
        "Alternative Rock": "Rock",
        "Punk": "Rock",
        "Metal": "Metal",
        "Melodic Death Metal": "Metal",
        "R&B_Soul": "R&B",
        "Alternative R&B": "R&B",
        "Contemporary R&B": "R&B",
        "Latin Ballad": "Pop",
        "Ballad": "Pop",
        "Bolero": "Latin",
        "Cumbia": "Cumbia",
        "Bachata": "Bachata",
        "Salsa": "Salsa",
        "Reggae": "Reggae"
    }
}


def check_dependencies() -> bool:
    """
    Verifica dependencias al arrancar y SOLO informa de las que faltan.

    Nunca instala nada por su cuenta (y menos con sudo): muestra el
    comando manual para que lo ejecute el usuario si quiere.
    """
    YELLOW = "\033[93m"
    RESET = "\033[0m"

    PYTHON_DEPS = [
        ("yt-dlp",   "yt_dlp"),
        ("mutagen",  "mutagen"),
        ("requests", "requests"),
    ]

    missing_py = []
    for pip_name, import_name in PYTHON_DEPS:
        try:
            __import__(import_name)
        except ImportError:
            missing_py.append(pip_name)

    missing_ffmpeg = not shutil.which("ffmpeg")

    if IS_TERMUX and not (Path.home() / "storage").exists():
        print(f"  {YELLOW}⚠ Almacenamiento de Termux no inicializado.{RESET}")
        print("    Ejecuta primero: termux-setup-storage\n")
        return False

    if not missing_py and not missing_ffmpeg:
        return True

    print(f"\n  {YELLOW}⚠ Faltan dependencias (no instalo nada sin tu permiso):{RESET}")
    if missing_py:
        print(f"    · Python: {', '.join(missing_py)}")
        print(f"      Instálalas tú con:  {sys.executable} -m pip install "
              + " ".join(missing_py))
        print("      (sin yt-dlp no se puede descargar; sin mutagen/requests,")
        print("       la detección de género se limita a reglas locales)")
    if missing_ffmpeg:
        print("    · ffmpeg (necesario para convertir audio al descargar)")
        if IS_TERMUX:
            print("      Instálalo tú con:  pkg install ffmpeg")
        elif sys.platform == "win32":
            print("      Instálalo tú con:  winget install ffmpeg -e")
        elif shutil.which("apt"):
            print("      Instálalo tú con:  sudo apt install ffmpeg")
        elif shutil.which("pacman"):
            print("      Instálalo tú con:  sudo pacman -S ffmpeg")
        else:
            print("      Instálalo con el gestor de paquetes de tu sistema.")
    print()
    return False


def load() -> dict:
    if CONFIG_FILE.exists():
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        cfg = {**DEFAULTS, **data}
    else:
        cfg = dict(DEFAULTS)
    cfg["music_dir"] = str(Path(str(cfg.get("music_dir", ""))).expanduser())
    return cfg


def save(cfg: dict):
    CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)


def setup_wizard() -> dict:
    cfg = load()
    print("\n─── Configuración ───")

    music = input(f"  Carpeta de música [{cfg['music_dir']}]: ").strip()
    if music:
        cfg["music_dir"] = str(Path(music).expanduser())

    email = input(f"  Email para MusicBrainz [{cfg['email'] or 'vacío'}]: ").strip()
    if email:
        cfg["email"] = email

    save(cfg)
    print("  ✓ Configuración guardada.\n")
    return cfg
