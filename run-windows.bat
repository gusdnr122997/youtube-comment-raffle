@echo off
rem YouTube comment raffle launcher: opens index.html in an app window (no address bar).
setlocal
set "APP=%~dp0index.html"
set "URL=file:///%APP:\=/%"
rem Local server enables the AI check. Without Python the page still opens as a file.
set "SRV="
for /f "delims=" %%u in ('py -3 "%~dp0server.py" --ensure 2^>nul') do set "SRV=%%u"
if not defined SRV for /f "delims=" %%u in ('python "%~dp0server.py" --ensure 2^>nul') do set "SRV=%%u"
if defined SRV set "URL=%SRV%"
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
