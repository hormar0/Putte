@echo off
title Putte cleanup
:: Putte cleanup - removes only safe-to-delete files in C:\kastrup.
:: KEEPS: kastrup.env, data\ms365_token.json and other sign-in/data files, the running Python, all .bat/.ps1/.py files.
set "DST=C:\kastrup"
echo Cleaning %DST% ...
if exist "%DST%\__pycache__" ( rmdir /s /q "%DST%\__pycache__" & echo removed __pycache__ )
if exist "%DST%\app\__pycache__" ( rmdir /s /q "%DST%\app\__pycache__" & echo removed app\__pycache__ )
if exist "%DST%\static\__pycache__" ( rmdir /s /q "%DST%\static\__pycache__" & echo removed static\__pycache__ )
if exist "%DST%\data" (
  for %%F in ("%DST%\data\*.log.1" "%DST%\data\*.log.2" "%DST%\data\*.log.3" "%DST%\data\*.old") do if exist %%F ( del /q %%F & echo removed %%~nxF )
)
if exist "%DST%\py-embed.zip" ( del /q "%DST%\py-embed.zip" & echo removed py-embed.zip )
if exist "%DST%\putte-start.log.old" ( del /q "%DST%\putte-start.log.old" & echo removed putte-start.log.old )
echo Done. kastrup.env, tokens and logs are kept.
pause
