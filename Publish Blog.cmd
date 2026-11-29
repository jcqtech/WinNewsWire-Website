@echo off
setlocal
where pyw >nul 2>nul
if not errorlevel 1 (
    start "" pyw -3 "%~dp0scripts\publish_blog_gui.py" %*
    exit /b 0
)
where pythonw >nul 2>nul
if not errorlevel 1 (
    start "" pythonw "%~dp0scripts\publish_blog_gui.py" %*
    exit /b 0
)
where py >nul 2>nul
if not errorlevel 1 (
    py -3 "%~dp0scripts\publish_blog_gui.py" %*
    if errorlevel 1 pause
    exit /b
)
where python >nul 2>nul
if not errorlevel 1 (
    python "%~dp0scripts\publish_blog_gui.py" %*
    if errorlevel 1 pause
    exit /b
)
echo Python 3.10 or newer is required.
echo Install Python from https://www.python.org/downloads/windows/
echo Include Tcl/Tk and the Python launcher during installation.
pause
exit /b 1
