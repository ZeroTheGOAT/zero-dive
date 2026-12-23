@echo off
rem Makes ZeroDive.exe with the C# compiler that is part of Windows.
cd /d "%~dp0"
"%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:winexe /optimize+ /win32icon:..\zerodive\zerodive.ico /reference:System.Windows.Forms.dll /out:..\ZeroDive.exe ZeroDive.cs
