#!/bin/bash
# AfterTune - Lanzador
# Opera SIEMPRE en su propio directorio (donde vive este script), nunca en
# el directorio desde el que se invoca. No instala paquetes del sistema
# con sudo sin preguntar antes.
set -e

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
VENV="$SCRIPT_DIR/.venv"

GREEN='\033[0;32m'
CYAN='\033[0;36m'
YELLOW='\033[1;33m'
NC='\033[0m'

echo -e "${CYAN}╔══════════════════════════════════════╗${NC}"
echo -e "${CYAN}║       🎵  Iniciando AfterTune        ║${NC}"
echo -e "${CYAN}╚══════════════════════════════════════╝${NC}"

# Instalar un paquete del sistema SOLO con confirmación explícita.
install_pkg() {
    local pkg="$1"
    if [ ! -t 0 ]; then
        echo -e "${YELLOW}⚠ Falta '$pkg' y no hay terminal para preguntar.${NC}"
        echo "  Instálalo manualmente y vuelve a intentarlo."
        return 1
    fi
    read -r -p "  ¿Instalar '$pkg' ahora? Puede pedir tu contraseña de sudo. [s/N]: " answer
    case "$answer" in
        s|S|si|SI|sí|y|Y|yes) ;;
        *) echo "  Cancelado. Instala '$pkg' manualmente cuando quieras."; return 1 ;;
    esac
    if command -v pkg &> /dev/null; then        # Termux (sin sudo)
        pkg install -y "$pkg"
    elif command -v apt &> /dev/null; then      # Debian/Ubuntu
        sudo apt update && sudo apt install -y "$pkg"
    elif command -v pacman &> /dev/null; then   # Arch Linux
        sudo pacman -Sy --noconfirm "$pkg"
    else
        echo -e "${YELLOW}⚠ No sé instalar '$pkg' en este sistema; hazlo manualmente.${NC}"
        return 1
    fi
}

if ! command -v python3 &> /dev/null; then
    echo -e "${YELLOW}⚠ Python no encontrado.${NC}"
    install_pkg python3 || install_pkg python || exit 1
fi

if ! command -v ffmpeg &> /dev/null; then
    echo -e "${YELLOW}⚠ FFmpeg no encontrado (necesario para descargar/convertir audio).${NC}"
    install_pkg ffmpeg || echo "  Sigo sin ffmpeg: organizar funciona, descargar no."
fi

# Entorno virtual: solo el de ESTE proyecto.
if [ -d "$VENV" ] && [ ! -f "$VENV/bin/activate" ]; then
    echo -e "${YELLOW}⚠ El entorno virtual del proyecto ($VENV) está incompleto.${NC}"
    if [ -t 0 ]; then
        read -r -p "  ¿Borrarlo y recrearlo? Solo se borra esa carpeta. [s/N]: " answer
        case "$answer" in
            s|S|si|SI|sí|y|Y|yes) rm -rf -- "$VENV" ;;
            *) echo "  Cancelado."; exit 1 ;;
        esac
    else
        echo "  Bórralo manualmente ($VENV) y vuelve a intentarlo."
        exit 1
    fi
fi

if [ ! -d "$VENV" ]; then
    echo "  Configurando el sistema por primera vez..."
    if ! python3 -m venv "$VENV"; then
        echo -e "${YELLOW}⚠ No se pudo crear el entorno virtual (¿falta python3-venv?).${NC}"
        install_pkg python3-venv || exit 1
        python3 -m venv "$VENV"
    fi
fi

# shellcheck disable=SC1091
source "$VENV/bin/activate"
echo "  Sincronizando dependencias de AfterTune..."
pip install -e "$SCRIPT_DIR" --quiet --no-warn-script-location

echo -e "  ${GREEN}✔ Sistema listo.${NC}\n"
exec aftertune "$@"
