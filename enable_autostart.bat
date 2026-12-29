@echo off
rem Adds the weather widget to Windows startup (runs automatically at login).
set "SRC=%~dp0weather_widget.py"
set "VBS=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\WeatherWidget.vbs"

> "%VBS%" echo Set ws = CreateObject("WScript.Shell")
>>"%VBS%" echo ws.Run "pythonw ""%SRC%""", 0, False

echo Widget will start automatically at your next login.
echo To remove it: delete "WeatherWidget.vbs" from the Startup folder.
pause
