@echo off
setlocal
title 安装 PyInstaller（只需一次）
echo ==========================================================
echo   安装 PyInstaller，用来把本工具打包成单个 exe
echo   这一步只需要做一次，需要联网
echo ==========================================================
echo.
set "PYEXE="
call :probe python
call :probe py
if defined PYEXE goto have
call :scan
:have
if not defined PYEXE goto nopython
echo 使用解释器: %PYEXE%
echo.
%PYEXE% -m pip install --disable-pip-version-check --user pyinstaller
if errorlevel 1 goto failed
echo.
echo --- 验证是否装好 ---
%PYEXE% -c "import PyInstaller,sys;print('PyInstaller',PyInstaller.__version__,'from',sys.executable)"
if errorlevel 1 goto failed
echo.
echo [成功] PyInstaller 已装好，现在可以打包了。
goto end
:nopython
echo [失败] 没找到 Python。
echo        请先安装 Python 3.10+，安装时勾选 "Add python.exe to PATH"。
goto end
:failed
echo.
echo [失败] 上面有错误信息（常见原因：没有联网、pip 被墙）。
:end
echo.
pause
exit /b
:probe
if defined PYEXE goto :eof
where %1 >nul 2>nul
if not errorlevel 1 set "PYEXE=%1"
goto :eof
:scan
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do if not defined PYEXE if exist "%%D\python.exe" set "PYEXE=%%D\python.exe"
for /d %%D in ("C:\Python3*") do if not defined PYEXE if exist "%%D\python.exe" set "PYEXE=%%D\python.exe"
goto :eof