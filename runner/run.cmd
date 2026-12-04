@echo off
rem Double-click: the start menu of the regression tests. Set the box and its log folder here.
set BOX=192.168.1.100
set LOGS=x:/home/root/logs
set PYTHONDONTWRITEBYTECODE=1
python "%~dp0regression.py" --host %BOX% --logs "%LOGS%" --menu %*
pause
