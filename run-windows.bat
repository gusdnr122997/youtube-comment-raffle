@echo off
rem YouTube comment raffle launcher: opens index.html in an app window (no address bar).
setlocal
set "APP=%~dp0index.html"
set "URL=file:///%APP:\=/%"
rem Local server enables the AI check. If it cannot start, show why and open as a file.
set "SRV="
set "PY="
py -3 -c "" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "" >nul 2>nul && set "PY=python"
if not defined PY python3 -c "" >nul 2>nul && set "PY=python3"
if not defined PY goto nopython
for /f "delims=" %%u in ('%PY% "%~dp0server.py" --ensure') do set "SRV=%%u"
if defined SRV goto ready
echo.
echo [!] The local server did not start (reason above). AI features are off.
pause
goto open
:nopython
echo [!] Python 3 was not found, so AI features are off.
echo     Install it from https://www.python.org/downloads/ and check "Add python.exe to PATH".
pause
goto open
:ready
set "URL=%SRV%"
:open
set "CHROME=%ProgramFiles%\Google\Chrome\Application\chrome.exe"
if not exist "%CHROME%" set "CHROME=%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"
if not exist "%CHROME%" set "CHROME=%LocalAppData%\Google\Chrome\Application\chrome.exe"
set "EDGE=%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"
if not exist "%EDGE%" set "EDGE=%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"
if exist "%CHROME%" goto chrome
if exist "%EDGE%" goto edge
start "" "%URL%"
exit /b
:chrome
start "" "%CHROME%" --app="%URL%" --window-size=1360,900
exit /b
:edge
start "" "%EDGE%" --app="%URL%" --window-size=1360,900
exit /b
