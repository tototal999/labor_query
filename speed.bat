@echo off
call "%~dp0start.bat" --speed
if not defined CI pause
