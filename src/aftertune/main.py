#!/usr/bin/env python3
import sys

# Verificar versión de Python antes de cualquier import
if sys.version_info < (3, 10):
    print(f"\n  ⚠ Python 3.10+ requerido. Tienes {sys.version_info.major}.{sys.version_info.minor}")
    print("  Actualiza Python y vuelve a intentarlo.\n")
    sys.exit(1)

import os
import argparse
from pathlib import Path

from . import config as cfg_module
from .downloader import search_and_download, download_and_organize
from .organizer import organize_folder, undo_manifest


def detect_usb() -> list:
    """Detecta dispositivos USB montados. Compatible con Linux, macOS, Windows y Termux."""
    drives = []
    IS_TERMUX = "com.termux" in str(Path.home())

    if IS_TERMUX:
        storage = Path.home() / "storage"
        if storage.exists():
            for d in sorted(storage.iterdir()):
                if d.name.startswith("external") and d.name != "external-0" and d.is_dir():
                    drives.append(d)

    elif sys.platform == "win32":
        import string, ctypes
        bitmask = ctypes.windll.kernel32.GetLogicalDrives()
        for letter in string.ascii_uppercase:
            if bitmask & 1:
                drive = Path(f"{letter}:\\")
                if ctypes.windll.kernel32.GetDriveTypeW(str(drive)) == 2:
                    drives.append(drive)
            bitmask >>= 1

    elif sys.platform == "darwin":
        volumes = Path("/Volumes")
        if volumes.exists():
            for d in volumes.iterdir():
                if d.is_dir() and d.name != "Macintosh HD":
                    drives.append(d)

    else:  # Linux
        import subprocess
        import json
        try:
            # Usamos lsblk para obtener información detallada de los montajes
            # RM=1 significa extraíble, TRAN=usb indica conexión USB
            cmd = ["lsblk", "-J", "-o", "MOUNTPOINT,RM,TRAN"]
            result = subprocess.run(cmd, capture_output=True, text=True)
            if result.returncode == 0:
                data = json.loads(result.stdout)
                for device in data.get("blockdevices", []):
                    # lsblk puede devolver una lista de particiones en 'children'
                    parent_rm = device.get("rm")
                    parent_tran = device.get("tran")
                    devices_to_check = [device]
                    if "children" in device:
                        for child in device["children"]:
                            # Heredar rm y tran del padre si el hijo no los define o son nulos
                            if child.get("rm") is None:
                                child["rm"] = parent_rm
                            if child.get("tran") is None:
                                child["tran"] = parent_tran
                            devices_to_check.append(child)
                    
                    for dev in devices_to_check:
                        mount = dev.get("mountpoint")
                        if mount and Path(mount).is_dir():
                            # Criterio: Es extraíble O es transporte USB
                            is_removable = dev.get("rm") == "1" or dev.get("rm") is True
                            is_usb = dev.get("tran") == "usb"
                            
                            # Evitamos discos internos SATA/NVMe
                            if is_removable or is_usb:
                                drives.append(Path(mount))
        except Exception:
            # Fallback al método básico si lsblk falla
            user = os.environ.get("USER", "")
            for base in [Path("/media") / user, Path("/run/media") / user]:
                if base.exists():
                    for d in base.iterdir():
                        if d.is_dir() and d.is_mount():
                            drives.append(d)

    # Eliminar duplicados manteniendo el orden
    return list(dict.fromkeys(drives))


def choose_usb(usb: list, input_fn=input, print_fn=print):
    """Pide al usuario que elija un USB; nunca se auto-elige el primero.

    Con un solo USB pide confirmación explícita; con varios, elección
    numerada. Devuelve el Path elegido o None (ninguno / cancelado).
    """
    if not usb:
        return None
    print_fn("\n  💾 Dispositivos USB detectados:")
    for i, d in enumerate(usb, 1):
        print_fn(f"    [{i}] {d}")
    print_fn("    [0] Ninguno (usar la carpeta de música)")
    if len(usb) == 1:
        answer = input_fn(f"  ¿Usar {usb[0]} como destino? [s/N]: ").strip().lower()
        return usb[0] if answer in ("s", "si", "sí", "y", "yes") else None
    answer = input_fn("  Elige un número [0]: ").strip()
    if answer.isdigit() and 1 <= int(answer) <= len(usb):
        return usb[int(answer) - 1]
    return None


def clear():
    os.system("cls" if os.name == "nt" else "clear")


def header():
    print("╔══════════════════════════════════════╗")
    print("║       🎵  Music Organizer            ║")
    print("╚══════════════════════════════════════╝")


def print_menu(cfg: dict, usb: list, selected_usb):
    print(f"\n  Carpeta : {cfg['music_dir']}")
    if usb and selected_usb:
        print(f"  💾 USB   : {selected_usb}  →  destino elegido  [U] para cambiar")
    elif usb:
        print(f"  💾 USB   : {len(usb)} detectado(s), ninguno elegido  [U] para elegir")
    print()
    print("  [1] Buscar y descargar canción")
    print("  [2] Organizar carpeta existente (vista previa y confirmación)")
    print("  [3] Configuración")
    if usb:
        print("  [U] Elegir/cambiar USB de destino")
    print("  [4] Salir")
    print()


def menu_download(cfg: dict, auto_mode: bool = False, dest_usb=None):
    entrada = input("  Nombre o URL: ").strip()
    if not entrada:
        print("  Entrada vacía, cancelado.")
        return

    print("\n  Formato de audio:")
    print("  [1] mp3 (por defecto)")
    print("  [2] flac")
    print("  [3] m4a")
    fmt = {"1": "mp3", "2": "flac", "3": "m4a"}.get(input("  Opción [1]: ").strip(), "mp3")

    if dest_usb:
        dest = Path(dest_usb).expanduser()
        print(f"  💾 Descargando en USB: {dest}")
    else:
        dest = Path(cfg["music_dir"]).expanduser()
    dest.mkdir(parents=True, exist_ok=True)

    es_url = entrada.startswith("http://") or entrada.startswith("https://")
    if es_url:
        download_and_organize(url=entrada, dest_dir=dest, cfg=cfg,
                              audio_format=fmt, auto_mode=auto_mode)
    else:
        search_and_download(query=entrada, dest_dir=dest, cfg=cfg,
                            audio_format=fmt, auto_mode=auto_mode)
    input("\n  Pulsa Enter para continuar...")


def menu_organize(cfg: dict, auto_mode: bool = False, dest_usb=None):
    print("\n  --- Organización de Carpeta ---")
    print("  Organizar MUEVE los archivos a subcarpetas por género (no copia).")
    print("  Primero verás el plan completo y tendrás que confirmarlo.")
    if dest_usb:
        print(f"  [M] Carpeta de música  ({cfg['music_dir']})")
        print(f"  [U] USB elegido        ({dest_usb})")
        print(f"  [O] Otra carpeta personalizada")
        print()
        opcion = input("  ¿Qué carpeta quieres organizar? [M/U/O]: ").strip().upper()
        if opcion == "U":
            src = Path(dest_usb).expanduser()
        elif opcion == "O":
            src_input = input("  Introduce la ruta completa: ").strip()
            src = Path(src_input).expanduser() if src_input else Path(cfg["music_dir"]).expanduser()
        else:
            src = Path(cfg["music_dir"]).expanduser()
    else:
        src_input = input(f"  Carpeta a organizar [{cfg['music_dir']}]: ").strip()
        src = Path(src_input).expanduser() if src_input else Path(cfg["music_dir"]).expanduser()

    if not src.exists():
        print(f"  ⚠ La carpeta no existe: {src}")
        input("  Pulsa Enter para continuar...")
        return

    print(f"\n  ¿Destino de la organización?")
    print(f"  [1] En la misma carpeta ({src})")
    print(f"  [2] En la carpeta base de música ({cfg['music_dir']})")
    dest_opt = input("  Opción [1]: ").strip()
    dest = Path(cfg["music_dir"]).expanduser() if dest_opt == "2" else src

    # Vista previa + confirmación explícita dentro de organize_folder.
    organize_folder(src=src, dest=dest, cfg=cfg)
    input("\n  Pulsa Enter para continuar...")


def menu_config(cfg: dict) -> dict:
    updated = cfg_module.setup_wizard()
    input("  Pulsa Enter para continuar...")
    return updated


def _load_cfg(interactive: bool) -> dict:
    try:
        if interactive and not cfg_module.CONFIG_FILE.exists():
            clear()
            header()
            print("\n  Primera ejecución — vamos a configurar el proyecto.\n")
            return cfg_module.setup_wizard()
        return cfg_module.load()
    except Exception as e:
        print(f"  ⚠ Error cargando configuración: {e}")
        return dict(cfg_module.DEFAULTS)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="aftertune",
        description="AfterTune / Music Organizer: descarga y organiza música por género. "
                    "Organizar MUEVE archivos; por defecto muestra el plan y pide confirmación.")
    parser.add_argument("--auto", action="store_true",
                        help="Modo automático al descargar: no pregunta el género")
    parser.add_argument("--organize", nargs="?", const="", metavar="CARPETA",
                        help="Organizar CARPETA (por defecto, la de música) y salir. "
                             "Muestra el plan y pide confirmación salvo --yes.")
    parser.add_argument("--dest", metavar="CARPETA",
                        help="Destino de --organize (por defecto, la propia carpeta)")
    parser.add_argument("--dry-run", action="store_true",
                        help="Solo mostrar el plan origen → destino; no mover nada")
    parser.add_argument("--yes", "--apply", dest="assume_yes", action="store_true",
                        help="Aplicar el plan sin pedir confirmación (para scripts)")
    parser.add_argument("--manifest", metavar="RUTA",
                        help="Ruta del manifiesto JSON de movimientos")
    parser.add_argument("--undo", metavar="MANIFIESTO",
                        help="Deshacer los movimientos de un manifiesto y salir")
    args = parser.parse_args(argv)

    # --- Modo no interactivo: deshacer ---
    if args.undo:
        try:
            result = undo_manifest(Path(args.undo), dry_run=args.dry_run,
                                   assume_yes=args.assume_yes)
        except Exception as e:
            print(f"  ⚠ No se pudo deshacer: {e}")
            return 1
        return result.exit_code

    # --- Modo no interactivo: organizar ---
    if args.organize is not None:
        cfg = _load_cfg(interactive=False)
        src = Path(args.organize).expanduser() if args.organize \
            else Path(cfg["music_dir"]).expanduser()
        dest = Path(args.dest).expanduser() if args.dest else src
        if not args.assume_yes and not args.dry_run and not sys.stdin.isatty():
            print("  ⚠ Sin terminal interactiva no pido confirmación a ciegas: "
                  "usa --dry-run para ver el plan o --yes para aplicarlo.")
            return 2
        result = organize_folder(
            src=src, dest=dest, cfg=cfg, dry_run=args.dry_run,
            assume_yes=args.assume_yes,
            manifest_path=Path(args.manifest).expanduser() if args.manifest else None)
        return result.exit_code

    # --- Modo interactivo (menú) ---
    cfg = _load_cfg(interactive=True)
    cfg_module.check_dependencies()  # solo informa; nunca instala nada

    selected_usb = None
    usb_decided_for = None  # conjunto de USB sobre el que ya se preguntó

    while True:
        clear()
        header()
        if args.auto:
            print("\n  [Modo automático activado]\n")

        usb = detect_usb()
        usb_key = tuple(str(d) for d in usb)
        if usb and usb_key != usb_decided_for:
            # Nunca auto-elegir el primer USB en silencio.
            selected_usb = choose_usb(usb)
            usb_decided_for = usb_key
        if selected_usb is not None and selected_usb not in usb:
            selected_usb = None
        print_menu(cfg, usb, selected_usb)

        try:
            choice = input("  Opción: ").strip().upper()
        except (KeyboardInterrupt, EOFError):
            print("\n\n  Hasta luego.\n")
            return 0

        if choice == "1":
            menu_download(cfg, args.auto, selected_usb)
        elif choice == "2":
            menu_organize(cfg, args.auto, selected_usb)
        elif choice == "3":
            cfg = menu_config(cfg)
        elif choice == "U" and usb:
            selected_usb = choose_usb(usb)
            usb_decided_for = usb_key
        elif choice == "4":
            print("\n  Hasta luego.\n")
            return 0
        else:
            print("  Opción no válida.")


if __name__ == "__main__":
    sys.exit(main())
