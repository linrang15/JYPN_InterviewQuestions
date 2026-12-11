@echo off
chcp 936 >nul
setlocal
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo [错误] 未找到 python，请先安装 Python 3.10+ 并勾选 Add to PATH。
  pause
  exit /b 1
)

if not exist .venv (
  python -m venv .venv
)
call .venv\Scripts\activate.bat

python -m pip install --upgrade pip
python -m pip install -r requirements.txt

python -m PyInstaller build.spec --noconfirm
if errorlevel 1 (
  echo [错误] 打包失败，请查看上方日志。
  pause
  exit /b 1
)

if not exist Releases mkdir Releases
copy /Y "dist\豆瓣热映.exe" "Releases\豆瓣热映.exe" >nul

echo.
echo 打包完成：Releases\豆瓣热映.exe
pause
