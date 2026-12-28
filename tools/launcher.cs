// The program people double-click. It starts the dashboard with the Python that lies next to it. For the dashboard it also looks
// for a newer release and puts it in the place of this one: --check, --update <process id of the dashboard> <its arguments>.
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Net;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

[assembly: AssemblyTitle("Live Stats Dashboard (Tango)")]
[assembly: AssemblyProduct("Live Stats Dashboard (Tango)")]
[assembly: AssemblyDescription("Goods dashboard for Anno 117: Pax Romana")]
[assembly: AssemblyCompany("Tangos-Mods")]
[assembly: AssemblyCopyright("Copyright (C) 2026 Tango, GPL-3.0, github.com/Tangos-Mods/Live-Stats-Dashboard")]
[assembly: AssemblyVersion("@VERSION@.0")]

static class Launcher
{
    const string Program = "Live-Stats-Dashboard.exe";          // its name in the ZIP; people may rename it
    static readonly string Self = Assembly.GetExecutingAssembly().Location;
    static readonly string Home = Path.GetDirectoryName(Self);
    // Some people extract the ZIP into a folder with other things in it. So everything of this program has names that nobody else uses.
    static readonly string Files = Path.Combine(Home, "Live-Stats-Dashboard-files");
    // during an update: the download, what was unpacked from it, and what it replaces
    static readonly string Zip = Path.Combine(Home, "Live-Stats-Dashboard-update-new.zip"), New = Path.Combine(Home, "Live-Stats-Dashboard-update-new");
    static readonly string Old = Path.Combine(Home, "Live-Stats-Dashboard-update-old");
    static readonly string Fresh = Path.Combine(New, "Live-Stats-Dashboard");

    static int Main(string[] arguments)
    {
        SetDefaultDllDirectories(0x800);                        // Windows' own libraries only, none that lie next to this program
        if (arguments.Length > 0 && (arguments[0] == "--check" || arguments[0] == "--update"))
            try
            {
                Release release = Newer();
                if (arguments[0] == "--check") Console.Out.Write(release == null ? "" : release.Version);
                else Update(release, int.Parse(arguments[1]), Line(arguments.Skip(2)));
                return 0;
            }
            catch (Exception error)                             // the dashboard writes it to its log
            {
                Console.Error.Write(error.Message);
                return 1;
            }
        bool german = CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "de";
        try
        {
            Alone(() =>
            {
                Repair();
                if (!Complete(Files))
                    throw new Exception(german
                        ? "Entpacke zuerst die ganze ZIP-Datei und starte das Programm dann aus dem entpackten Ordner. Es braucht die Dateien, die dort neben ihm liegen.\n\nFür den Desktop kannst du eine Verknüpfung anlegen."
                        : "Extract the whole ZIP file first, then start the program from the extracted folder. It needs the files next to it.\n\nFor your desktop you can create a shortcut.");
                Stop(folder => folder != Files);
                RemoveFormer();
            });
            ProcessStartInfo start = new ProcessStartInfo(Python(Files), Line(new[] { Script(Files) }.Concat(arguments)));
            start.UseShellExecute = false;
            start.WorkingDirectory = Home;
            start.EnvironmentVariables["LIVE_STATS_EXE"] = Self;                    // so that the dashboard can ask for updates
            Process dashboard = Process.Start(start);
            // 0: a dashboard was already running, 2: it has shown the reason itself
            if (dashboard.WaitForExit(5000) && dashboard.ExitCode != 0 && dashboard.ExitCode != 2)
                throw new Exception(german
                    ? "Das Dashboard ist gleich wieder ausgegangen. Vielleicht sperrt ein Virenscanner eine Datei. Starte das Programm noch einmal oder entpacke die ZIP-Datei neu."
                    : "The dashboard stopped right after the start. A virus scanner may be blocking a file. Start the program again, or extract the ZIP file once more.");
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

    // Arguments as a program takes them apart again: a quote and the backslashes before it need one backslash more each.
    static string Line(IEnumerable<string> arguments)
    {
        StringBuilder line = new StringBuilder();
        foreach (string argument in arguments)
        {
            int slashes = 0;
            line.Append(line.Length > 0 ? " \"" : "\"");
            foreach (char c in argument)
            {
                if (c == '"') line.Append('\\', slashes + 1);
                slashes = c == '\\' ? slashes + 1 : 0;
                line.Append(c);
            }
            line.Append('\\', slashes).Append('"');
        }
        return line.ToString();
    }

    // The program may be started twice at once, or during an update.
    static void Alone(Action work)
    {
        Mutex mutex = null;
        bool mine = false;
        try
        {
            mutex = new Mutex(false, "Live Stats Dashboard launcher");
            mine = mutex.WaitOne(60000);                        // else the other one takes too long: go on without it
        }
        catch (AbandonedMutexException) { mine = true; }
        catch (UnauthorizedAccessException) { }                 // the name belongs to somebody else
        catch (WaitHandleCannotBeOpenedException) { }
        try { work(); }
        finally
        {
            if (mine) mutex.ReleaseMutex();
            if (mutex != null) mutex.Dispose();
        }
    }

    // Other dashboards make way for this one. They run in <folder>\runtime, see Files.
    static void Stop(Predicate<string> chosen)
    {
        foreach (Process process in Process.GetProcessesByName("pythonw"))
            try
            {
                string folder = Path.GetDirectoryName(Path.GetDirectoryName(process.MainModule.FileName));
                if (folder != null && Complete(folder) && chosen(string.Equals(folder, Files, StringComparison.OrdinalIgnoreCase) ? Files : folder)) Stop(process);
            }
            catch (Win32Exception) { }                          // of another user, or it is just ending
            catch (InvalidOperationException) { }
            catch (NullReferenceException) { }                  // MainModule while a process starts or ends
            catch (IOException) { }                             // its path is too long for .NET
    }

    static void Stop(Process process)
    {
        TerminateProcess(process.Handle, 0);                    // Kill() ends it with -1, a crash for its launcher
        process.WaitForExit(5000);
    }

    // Up to version 1.2.0 the program unpacked itself into the user's profile.
    static void RemoveFormer()
    {
        string local = Environment.GetEnvironmentVariable("LOCALAPPDATA") ?? Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        string programs = Path.Combine(local, "Live Stats Dashboard", "program");
        if (!Directory.Exists(programs) || Home.StartsWith(programs, StringComparison.OrdinalIgnoreCase)) return;
        try
        {
            string old = programs + ".old";
            if (Directory.Exists(old)) Directory.Delete(old, true);
            Directory.Move(programs, old);                      // all of it, or nothing if something is still in use
            Directory.Delete(old, true);
        }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
    }

    sealed class Release { public string Version, Url, Hash; }

    // The newest release if it is newer than this program, else null.
    static Release Newer()
    {
        ServicePointManager.SecurityProtocol = (SecurityProtocolType)3072;          // TLS 1.2, which .NET does not offer by itself here
        string text;
        using (WebResponse answer = Get("@LATEST@"))
        using (StreamReader reader = new StreamReader(answer.GetResponseStream()))
            text = reader.ReadToEnd();
        Dictionary<string, object> release = (Dictionary<string, object>)new JavaScriptSerializer().DeserializeObject(text);
        string version = ((string)release["tag_name"]).TrimStart('v');
        if (new Version(version) <= new Version("@VERSION@")) return null;
        foreach (Dictionary<string, object> asset in (object[])release["assets"])
        {
            string hash = asset["digest"] as string ?? "";
            if ((string)asset["name"] == "Live-Stats-Dashboard.zip" && hash.StartsWith("sha256:"))
                return new Release { Version = version, Url = (string)asset["browser_download_url"], Hash = hash.Substring(7) };
        }
        return null;
    }

    static WebResponse Get(string url)
    {
        HttpWebRequest request = (HttpWebRequest)WebRequest.Create(url);
        request.UserAgent = "Live-Stats-Dashboard/@VERSION@";                       // GitHub refuses requests without one
        request.Timeout = request.ReadWriteTimeout = 30000;
        return request.GetResponse();
    }

    // Loads and unpacks the new version while the dashboard goes on, then closes it, puts the new files in the place of the old ones
    // and starts again. If that fails, the old version comes back.
    static void Update(Release release, int id, string line)
    {
        using (Process dashboard = Process.GetProcessById(id))                      // throws if it was closed
        {
            IntPtr handle = dashboard.Handle;                                       // from now on the number belongs to this process
            Environment.CurrentDirectory = Home;                                    // not in a folder that is to be replaced
            if (release == null)                                                    // the user has replaced the files already, by hand
            {
                Alone(() =>
                {
                    Close(dashboard);
                    Start(line, null);
                });
                return;
            }
            File.Delete(Zip);                                                       // of an update that was ended; fails if one is running
            // opened once and for nobody else, so what is unpacked is what was checked; while it is open, no start tidies up here
            FileStream file = new FileStream(Zip, FileMode.CreateNew, FileAccess.ReadWrite, FileShare.None);
            try
            {
                try { Unpack(release, file); }
                catch
                {
                    Clear(New);
                    throw;
                }
                Alone(() =>
                {
                    try { Close(dashboard); }
                    catch
                    {
                        Clear(New);
                        throw;
                    }
                    try
                    {
                        Swap();
                        Start(line, null);
                    }
                    catch (Exception error)
                    {
                        Restore();
                        Start(line, error.Message);
                        throw;
                    }
                    finally { Drop(file); }                                         // the program just started waits for us and tidies up
                    Clear(New);
                });
            }
            finally { Drop(file); }
        }
    }

    static void Close(Process dashboard)
    {
        if (dashboard.HasExited) throw new Exception("the dashboard was closed");
        Stop(dashboard);
        Stop(folder => folder == Files);
    }

    static void Unpack(Release release, FileStream file)
    {
        using (WebResponse answer = Get(release.Url)) answer.GetResponseStream().CopyTo(file);
        file.Position = 0;
        using (SHA256 sha = SHA256.Create())
            if (BitConverter.ToString(sha.ComputeHash(file)).Replace("-", "").ToLowerInvariant() != release.Hash)
                throw new Exception("the download has a wrong checksum");
        Clear(New);
        Clear(Old);
        if (Exists(New) || Exists(Old)) throw new Exception("files of an earlier update cannot be removed");      // they would get into the way
        using (ZipArchive archive = new ZipArchive(file, ZipArchiveMode.Read, true)) archive.ExtractToDirectory(New);
        if (!Complete(Path.Combine(Fresh, Path.GetFileName(Files))) || !File.Exists(Path.Combine(Fresh, Program))) throw new Exception("the download is incomplete");
    }

    static void Drop(FileStream file)
    {
        file.Dispose();
        Clear(Zip);
    }

    // An update replaces these two. The program comes last: Windows lets a running one be renamed, but not overwritten.
    static readonly string[] Parts = { Path.GetFileName(Files), Program };

    static string Place(string part) { return part == Program ? Self : Files; }

    static void Swap()
    {
        Directory.CreateDirectory(Old);
        foreach (string part in Parts)
        {
            Move(Place(part), Path.Combine(Old, part));
            Move(Path.Combine(Fresh, part), Place(part));
        }
    }

    // Swap() backwards. Nothing is deleted before all of it is back, so it can be cut short and done again at the next start.
    static void Restore()
    {
        foreach (string part in Parts.Reverse())
        {
            if (!Exists(Path.Combine(Old, part))) continue;
            if (Exists(Place(part)))
            {
                Clear(Path.Combine(Fresh, part));
                Move(Place(part), Path.Combine(Fresh, part));
            }
            Move(Path.Combine(Old, part), Place(part));
        }
        Clear(New);
        Clear(Old);
    }

    // What an update has left behind. If it was cut short, the old version comes back.
    static void Repair()
    {
        try { File.Delete(Zip); }
        catch (IOException) { return; }                         // an update is running
        if (File.Exists(Path.Combine(Fresh, Program)) && Directory.Exists(Old)) Restore();      // the program would have been the last
        Clear(New);
        Clear(Old);
    }

    // failure: why the update did not work, or null
    static void Start(string line, string failure)
    {
        ProcessStartInfo start = new ProcessStartInfo(Self, line) { UseShellExecute = false };
        start.EnvironmentVariables["LIVE_STATS_UPDATED"] = "1";                     // the page is open already
        start.EnvironmentVariables.Remove("LIVE_STATS_UPDATE_FAILED");
        if (failure != null) start.EnvironmentVariables["LIVE_STATS_UPDATE_FAILED"] = failure;
        Process.Start(start).Dispose();
    }

    static bool Exists(string path) { return File.Exists(path) || Directory.Exists(path); }

    static void Move(string from, string to)
    {
        Retry(() => { if (File.Exists(from)) File.Move(from, to); else Directory.Move(from, to); });
    }

    // Removes a file or a folder, or leaves it for the next start.
    static void Clear(string path)
    {
        if (!Exists(path)) return;
        try { Retry(() => { Unlock(path); if (File.Exists(path)) File.Delete(path); else Directory.Delete(path, true); }); }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
    }

    // Windows does not delete what is marked as read-only, and some programs for synchronising mark folders like this.
    static void Unlock(string path)
    {
        FileAttributes attributes = File.GetAttributes(path);
        if ((attributes & FileAttributes.ReadOnly) != 0) File.SetAttributes(path, attributes & ~FileAttributes.ReadOnly);
        if ((attributes & (FileAttributes.Directory | FileAttributes.ReparsePoint)) == FileAttributes.Directory)
            foreach (string entry in Directory.GetFileSystemEntries(path)) Unlock(entry);
    }

    // A virus scanner, or a program that is just ending, may hold a file for a moment.
    static void Retry(Action work)
    {
        for (int i = 0; ; i++)
            try
            {
                work();
                return;
            }
            catch (Exception error)
            {
                if (i == 20 || !(error is IOException || error is UnauthorizedAccessException)) throw;
                Thread.Sleep(250);
            }
    }

    [DllImport("kernel32.dll")] static extern bool TerminateProcess(IntPtr process, uint exitCode);
    [DllImport("kernel32.dll")] static extern bool SetDefaultDllDirectories(uint folders);
}
