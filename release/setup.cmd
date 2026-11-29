@echo off
"%~dp0mailtiday.exe" --smoke-test
if errorlevel 1 exit /b %errorlevel%
"%~dp0mailtiday.exe" --install
exit /b %errorlevel%
