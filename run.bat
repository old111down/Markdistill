@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion

cd /d "%~dp0"

REM 可选：在系统环境变量中设置 MARKDISTILL_CONDA_ENV / MARKDISTILL_PYTHON_VER 覆盖默认值
set "ENV_NAME=%MARKDISTILL_CONDA_ENV%"
if "%ENV_NAME%"=="" set "ENV_NAME=markdistill"

set "PYTHON_VER=%MARKDISTILL_PYTHON_VER%"
if "%PYTHON_VER%"=="" set "PYTHON_VER=3.12"

REM 可选：自定义 Anaconda 根目录（例如 set MARKDISTILL_CONDA_ROOT=D:\Anaconda）
if not "%MARKDISTILL_CONDA_ROOT%"=="" (
  if exist "%MARKDISTILL_CONDA_ROOT%\condabin\conda.bat" (
    set "PATH=%MARKDISTILL_CONDA_ROOT%\condabin;%MARKDISTILL_CONDA_ROOT%\Scripts;%PATH%"
  )
)

REM 双击运行时常见安装路径不在 PATH：按需加入 condabin
if exist "%USERPROFILE%\Anaconda3\condabin\conda.bat" (
  set "PATH=%USERPROFILE%\Anaconda3\condabin;%USERPROFILE%\Anaconda3\Scripts;%PATH%"
)
if exist "%LOCALAPPDATA%\anaconda3\condabin\conda.bat" (
  set "PATH=%LOCALAPPDATA%\anaconda3\condabin;%LOCALAPPDATA%\anaconda3\Scripts;%PATH%"
)
if exist "%USERPROFILE%\miniconda3\condabin\conda.bat" (
  set "PATH=%USERPROFILE%\miniconda3\condabin;%USERPROFILE%\miniconda3\Scripts;%PATH%"
)
if exist "C:\ProgramData\Anaconda3\condabin\conda.bat" (
  set "PATH=C:\ProgramData\Anaconda3\condabin;C:\ProgramData\Anaconda3\Scripts;%PATH%"
)
if exist "C:\ProgramData\miniconda3\condabin\conda.bat" (
  set "PATH=C:\ProgramData\miniconda3\condabin;C:\ProgramData\miniconda3\Scripts;%PATH%"
)

where conda >nul 2>&1
if errorlevel 1 (
  echo [错误] 未找到 conda。请安装 Anaconda 或 Miniconda。
  echo 若已安装，请将安装目录下的 condabin 与 Scripts 加入系统 PATH，或从「Anaconda Prompt」中运行本脚本。
  pause
  exit /b 1
)

if not exist "%~dp0requirements.txt" (
  echo [错误] 未找到 requirements.txt，请在本仓库根目录运行 run.bat。
  pause
  exit /b 1
)

call conda run -n "%ENV_NAME%" python --version >nul 2>&1
if errorlevel 1 (
  echo [setup] 创建 conda 环境 %ENV_NAME% （Python %PYTHON_VER%）...
  call conda create -n "%ENV_NAME%" python=%PYTHON_VER% -y
  if errorlevel 1 (
    echo [错误] conda create 失败。
    pause
    exit /b 1
  )
)

set "META_DIR=%~dp0.markdistill_conda"
if not exist "%META_DIR%" mkdir "%META_DIR%"
set "HASH_FILE=%META_DIR%\requirements.sha1"

pushd "%~dp0"
for /f "usebackq delims=" %%H in (`powershell -NoProfile -Command "(Get-FileHash -LiteralPath '.\requirements.txt' -Algorithm SHA1).Hash"`) do set "CUR_HASH=%%H"
popd

set "PREV_HASH="
if exist "%HASH_FILE%" set /p PREV_HASH=<"%HASH_FILE%"

if /i not "!CUR_HASH!"=="!PREV_HASH!" (
  echo [setup] 安装/更新依赖 ...
  call conda run -n "%ENV_NAME%" python -m pip install --upgrade pip -q
  call conda run -n "%ENV_NAME%" python -m pip install -r "%~dp0requirements.txt"
  if errorlevel 1 (
    echo [错误] pip install 失败。
    pause
    exit /b 1
  )
  echo !CUR_HASH!>"%HASH_FILE%"
)

echo [run] 启动 Document → Markdown ...
call conda run -n "%ENV_NAME%" --no-capture-output python -m src.main %*
exit /b %ERRORLEVEL%
