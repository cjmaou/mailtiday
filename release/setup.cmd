@echo off
"%~dp0mailtiday.exe" --smoke-test
if errorlevel 1 exit /b %errorlevel%
"%~dp0mailtiday.exe" --install
if errorlevel 1 exit /b %errorlevel%
"%~dp0mailtiday.exe" --setup-license
exit /b %errorlevel%
