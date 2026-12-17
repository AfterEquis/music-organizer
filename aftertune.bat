@echo off
:: AfterTune - Lanzador para Windows
:: Opera SIEMPRE en su propio directorio (%~dp0), nunca en el directorio
:: desde el que se invoca.

setlocal
set "SCRIPT_DIR=%~dp0"
set "VENV=%SCRIPT_DIR%.venv"

echo ------------------------------------------
echo         Iniciando AfterTune...
echo ------------------------------------------

:: 1. Comprobar Python
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [!] Python no encontrado. Por favor, instale Python desde python.org
    pause
    exit /b 1
)

:: 2. Entorno virtual del proyecto (no el del directorio actual)
if not exist "%VENV%\Scripts\activate.bat" (
    if exist "%VENV%" (
        echo [!] El entorno virtual del proyecto esta incompleto: %VENV%
        set /p ANSWER="    ¿Borrarlo y recrearlo? Solo se borra esa carpeta. [s/N]: "
        if /i not "%ANSWER%"=="s" exit /b 1
        rmdir /s /q "%VENV%"
    )
    echo [+] Configurando el sistema por primera vez...
    python -m venv "%VENV%"
    if %errorlevel% neq 0 (
        echo [!] No se pudo crear el entorno virtual.
        pause
        exit /b 1
    )
)

:: 3. Sincronizar dependencias desde la carpeta del proyecto
call "%VENV%\Scripts\activate.bat"
echo [+] Verificando componentes y sincronizando...
pip install -e "%SCRIPT_DIR%" --quiet --no-warn-script-location

:: 4. Lanzar la aplicación
echo.
echo [OK] Sistema listo. Abriendo AfterTune...
aftertune %*
set "EXIT_CODE=%errorlevel%"

deactivate
exit /b %EXIT_CODE%
