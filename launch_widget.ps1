$p = Start-Process pythonw -ArgumentList 'C:\Users\simonsa\AI\Pi_Project001\weather_widget.py' -PassThru
Start-Sleep 6
if ($p.HasExited) { Write-Output ("EXITED code " + $p.ExitCode) }
else { Write-Output ("RUNNING pid " + $p.Id + " title: '" + $p.MainWindowTitle + "'") }
