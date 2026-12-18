@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0" || goto error
set "PY=.venv\Scripts\python.exe"
if exist "%PY%" goto check
echo Создаём виртуальное окружение...
python -m venv .venv || goto error

:check
"%PY%" -c "import streamlit, plotly, requests; from importlib.metadata import version; import sys; sys.exit(any(version(n)!=v for n,v in (s.strip().split('==') for s in open('requirements.txt') if s.strip())))" >nul 2>&1
if errorlevel 1 goto install
"%PY%" -m pip check >nul 2>&1
if not errorlevel 1 goto launch

:install
echo Устанавливаем зависимости MoveWise...
"%PY%" -m pip install -r requirements.txt || goto error

:launch
echo MoveWise - http://127.0.0.1:8501
"%PY%" -m streamlit run app.py --server.headless=false --server.port=8501
if errorlevel 1 goto error
exit /b 0

:error
echo Не удалось запустить MoveWise. Проверьте Python, доступ к папке и сообщения выше.
pause
exit /b 1
