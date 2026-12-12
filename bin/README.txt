Programs bundled with ADB Flash Next. Everything in this folder is included in the built .exe and
in the source download, so nothing has to be installed separately.

1) payload-dumper-go.exe            (Apache-2.0)  -> put it directly in this folder
   Used by Auto Flash to extract partitions from payload.bin.

2) samsung-updater\                 (Brokkr Flash, GPL-3.0)  -> put the WHOLE portable folder here
   Used by "Samsung's Updater".
   - Download the Windows portable ZIP from https://github.com/Gabriel2392/brokkr-flash/releases
     (the file named Brokkr-<version>-windows-x64.zip, NOT the installer).
   - Copy EVERYTHING that is inside the ZIP's "brokkr" folder into bin\samsung-updater\ and keep its folders
     as they are. The result looks like this:

         bin\samsung-updater\bin\samsung-updater.exe     (brokkr.exe renamed)
         bin\samsung-updater\bin\Qt6Core.dll, Qt6Gui.dll, Qt6Widgets.dll, platforms\, ...
         bin\samsung-updater\redist\vc_redist.x64.exe    (Microsoft Visual C++ runtime installer)
         bin\samsung-updater\LICENSE

   - Rename bin\brokkr.exe to samsung-updater.exe. (If you forget, the app also accepts brokkr.exe.)
   - The app looks for the program in bin\samsung-updater\bin\ first, then in bin\samsung-updater\.
   - A lone .exe is not enough: Brokkr needs the Qt libraries that sit next to it, so keep the whole folder.
   - On a PC that never installed the Visual C++ runtime, run redist\vc_redist.x64.exe once.
   Keep Brokkr's LICENSE file in that folder: the GPL requires it to travel with the program.
