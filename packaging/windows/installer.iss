#ifndef AppVersion
#error AppVersion is required
#endif
[Setup]
AppId=ScaleOneLab.MediaConverter
AppName=Media Converter
AppVersion={#AppVersion}
AppPublisher=Scale One Lab
DefaultDirName={localappdata}\Programs\Scale One Lab\Media Converter
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
OutputDir=..\..\dist
OutputBaseFilename=MediaConverter-{#AppVersion}-win-x64-setup
SetupIconFile=..\..\build\app.ico
Compression=lzma2
SolidCompression=yes
UninstallDisplayIcon={app}\MediaConverter.exe
[Tasks]
Name: desktopicon; Description: "Create a desktop shortcut"; Flags: unchecked
[Files]
Source: "..\..\dist\MediaConverter\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
[Icons]
Name: "{userprograms}\Media Converter"; Filename: "{app}\MediaConverter.exe"
Name: "{userdesktop}\Media Converter"; Filename: "{app}\MediaConverter.exe"; Tasks: desktopicon

[Run]
Filename: "{sys}\compact.exe"; Parameters: "/C /I /EXE:LZX ""{app}\_internal\bin\ffmpeg.exe"" ""{app}\_internal\bin\ffprobe.exe"" ""{app}\_internal\bin\deno.exe"""; Flags: runhidden waituntilterminated
