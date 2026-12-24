// The program people double-click: starts the dashboard with the Python that comes with it.
using System;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("Live Stats Dashboard (Tango)")]
[assembly: AssemblyProduct("Live Stats Dashboard (Tango)")]
[assembly: AssemblyVersion("@VERSION@.0")]

static class Launcher
{
    static int Main()
    {
        string folder = AppDomain.CurrentDomain.BaseDirectory;
        string python = Path.Combine(folder, "runtime", "pythonw.exe"), script = Path.Combine(folder, "app", "dashboard.pyw");
        bool german = CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "de";
        try
        {
            if (!File.Exists(python) || !File.Exists(script))
                throw new FileNotFoundException(german
                    ? "Es fehlen Dateien. Entpacke zuerst die ganze ZIP-Datei und starte das Dashboard dann aus dem entpackten Ordner."
                    : "Files are missing. Extract the whole ZIP file first, then start the dashboard from the extracted folder.");
            Process dashboard = Process.Start(new ProcessStartInfo(python, "\"" + script + "\"") { UseShellExecute = false, WorkingDirectory = Path.Combine(folder, "app") });
            // 0: a dashboard was already running, 2: it has shown the reason itself
            if (dashboard.WaitForExit(5000) && dashboard.ExitCode != 0 && dashboard.ExitCode != 2)
                throw new Exception(german
                    ? "Das Dashboard ist gleich wieder ausgegangen. Vielleicht fehlt eine Datei oder ein Virenscanner sperrt sie. Entpacke die ZIP-Datei noch einmal."
                    : "The dashboard stopped right after the start. A file may be missing or blocked by a virus scanner. Extract the ZIP file again.");
            return 0;
        }
        catch (Exception error)
        {
            MessageBox.Show(error.Message, "Live Stats Dashboard (Tango)", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
