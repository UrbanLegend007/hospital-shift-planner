@echo off
rem Author: Lukas Urbanec, SPSE Jecna (school project, created with the help of the AI assistant Claude)
rem Starts the application without any development environment.
cd /d "%~dp0.."
rem Use "py" only if it can really be started, otherwise use "python".
set PYTHON=python
py -3 --version >nul 2>nul
if %errorlevel%==0 set PYTHON=py -3
%PYTHON% src\main.py
pause