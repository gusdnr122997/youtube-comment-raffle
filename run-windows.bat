@echo off
rem YouTube comment raffle launcher: opens index.html in an app window (no address bar).
setlocal
set "APP=%~dp0index.html"
set "URL=file:///%APP:\=/%"
set "CHROME=%ProgramFiles%\Google\Chrome\Application\chrome.exe"
if not exist "%CHROME%" set "CHROME=%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"
if not exist "%CHROME%" set "CHROME=%LocalAppData%\Google\Chrome\Application\chrome.exe"
set "EDGE=%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"
if not exist "%EDGE%" set "EDGE=%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"
if exist "%CHROME%" goto chrome
if exist "%EDGE%" goto edge
start "" "%APP%"
exit /b
:chrome
start "" "%CHROME%" --app="%URL%" --window-size=1360,900
exit /b
:edge
start "" "%EDGE%" --app="%URL%" --window-size=1360,900
exit /b
