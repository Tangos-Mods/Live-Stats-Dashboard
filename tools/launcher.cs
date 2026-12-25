// The program people double-click. It carries the dashboard and the Python for it inside itself,
// unpacks them once into the user's profile and starts the dashboard.
using System;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("Live Stats Dashboard (Tango)")]
[assembly: AssemblyProduct("Live Stats Dashboard (Tango)")]
[assembly: AssemblyVersion("@VERSION@.0")]

static class Launcher
{
    static int Main(string[] arguments)
    {
        bool german = CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "de";
        try
        {
            string folder = Unpack();
            string line = "\"" + Script(folder) + "\"";
            foreach (string argument in arguments) line += " \"" + argument + "\"";
            Process dashboard = Process.Start(new ProcessStartInfo(Python(folder), line) { UseShellExecute = false, WorkingDirectory = Path.Combine(folder, "app") });
            // 0: a dashboard was already running, 2: it has shown the reason itself
            if (dashboard.WaitForExit(5000) && dashboard.ExitCode != 0 && dashboard.ExitCode != 2)
            {
                TryDelete(folder);                              // so that the next start unpacks everything again
                throw new Exception(german
                    ? "Das Dashboard ist gleich wieder ausgegangen. Vielleicht sperrt ein Virenscanner eine Datei. Starte die EXE noch einmal."
                    : "The dashboard stopped right after the start. A virus scanner may be blocking a file. Start the EXE again.");
            }
            return 0;
        }
        catch (Exception error)
        {
            MessageBox.Show(error.Message, "Live Stats Dashboard (Tango)", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }

    static string Python(string folder) { return Path.Combine(folder, "runtime", "pythonw.exe"); }
    static string Script(string folder) { return Path.Combine(folder, "app", "dashboard.pyw"); }
    static bool Complete(string folder) { return File.Exists(Python(folder)) && File.Exists(Script(folder)); }

    // %LOCALAPPDATA%\Live Stats Dashboard\program\<this build>, unpacked if it is not there yet
    static string Unpack()
    {
        string local = Environment.GetEnvironmentVariable("LOCALAPPDATA") ?? Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        string programs = Path.Combine(local, "Live Stats Dashboard", "program");
        string folder = Path.Combine(programs, "@VERSION@-" + typeof(Launcher).Module.ModuleVersionId.ToString("N").Substring(0, 8));
        if (Complete(folder)) return folder;
        string fresh = folder + ".new" + Process.GetCurrentProcess().Id;
        using (Stream payload = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip"))
        using (ZipArchive archive = new ZipArchive(payload))
            archive.ExtractToDirectory(fresh);
        if (Complete(folder)) { TryDelete(fresh); return folder; }      // started twice at the same time
        if (Directory.Exists(folder)) Directory.Delete(folder, true);
        Directory.Move(fresh, folder);
        // earlier versions: a running one cannot be renamed and is left alone
        foreach (string old in Directory.GetDirectories(programs))
            if (old != folder)
                try { Directory.Move(old, old + ".old"); TryDelete(old + ".old"); }
                catch (IOException) { }
                catch (UnauthorizedAccessException) { }
        return folder;
    }

    static void TryDelete(string folder)
    {
        try { Directory.Delete(folder, true); }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
    }
}
