@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

if "%~1"=="" goto usage
if not "%~2"=="" goto too_many
if not exist "%~1\module\ocr\al_ocr.py" goto not_alas
if not exist "%~1\toolkit\python.exe" goto not_alas

where python >nul 2>nul
if errorlevel 1 goto try_py
python "%~dp0fix_alas.py" --alas "%~1"
set "RC=%errorlevel%"
goto done

:try_py
where py >nul 2>nul
if errorlevel 1 goto no_python
py -3 "%~dp0fix_alas.py" --alas "%~1"
set "RC=%errorlevel%"
goto done

:usage
echo 用法：用鼠标把 ALAS 安装文件夹拖到 fix-alas.bat 上再松手。
goto pauseout

:too_many
echo 请一次拖入一个 ALAS 文件夹。
goto pauseout

:not_alas
echo 请拖入 ALAS 安装文件夹（包含 module\ocr\al_ocr.py 和 toolkit\python.exe）：%~1
goto pauseout

:no_python
echo 请先安装 Python 3.10+ 以运行本工具。
goto pauseout

:done
echo.
pause
exit /b %RC%

:pauseout
echo.
pause
exit /b 1