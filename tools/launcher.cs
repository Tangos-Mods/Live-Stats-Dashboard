// The program people double-click. It carries the dashboard and the Python for it inside itself,
// unpacks them once into the user's profile and starts the dashboard. For the dashboard it also looks for a newer
// release and replaces itself by it: --check, --update <process id of the dashboard> <arguments of the dashboard>.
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
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

[assembly: AssemblyTitle("Live Stats Dashboard (Tango)")]
[assembly: AssemblyProduct("Live Stats Dashboard (Tango)")]
[assembly: AssemblyVersion("@VERSION@.0")]

static class Launcher
{
    static readonly string Self = Assembly.GetExecutingAssembly().Location;
    static readonly string Fresh = Self + ".update-new", Old = Self + ".update-old";

    static int Main(string[] arguments)
    {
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
            string folder;
            using (Mutex alone = new Mutex(false, "Live Stats Dashboard launcher"))     // the EXE may be started twice at once
            {
                try { alone.WaitOne(60000); }
                catch (AbandonedMutexException) { }
                folder = Unpack();
                Replace(folder);
                try { alone.ReleaseMutex(); }
                catch (ApplicationException) { }                // the other one took longer than a minute
            }
            ProcessStartInfo start = new ProcessStartInfo(Python(folder), Line(new[] { Script(folder) }.Concat(arguments)));
            start.UseShellExecute = false;
            start.WorkingDirectory = Path.Combine(folder, "app");
            start.EnvironmentVariables["LIVE_STATS_EXE"] = Self;                    // so that the dashboard can ask for updates
            Process dashboard = Process.Start(start);
            Remove(Fresh);
            Remove(Old);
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

    static string Line(IEnumerable<string> arguments) { return string.Join(" ", arguments.Select(a => "\"" + a + "\"")); }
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
        Retry(() => Directory.Move(fresh, folder));
        return folder;
    }

    // Other versions make way for this one: a running dashboard is stopped, then its files are removed.
    // Leftovers of an unpacking that was cut short go as well.
    static void Replace(string folder)
    {
        string programs = folder.Substring(0, folder.LastIndexOf('\\'));           // spelled as in folder
        foreach (string old in Directory.GetDirectories(programs))
        {
            if (old == folder) continue;
            foreach (Process process in Process.GetProcessesByName("pythonw"))
                try
                {
                    if (!process.MainModule.FileName.StartsWith(old + "\\", StringComparison.OrdinalIgnoreCase)) continue;
                    TerminateProcess(process.Handle, 0);                // Kill() ends it with -1, a crash for its launcher
                    process.WaitForExit(5000);
                }
                catch (Win32Exception) { }                              // of another user, or it is just ending
                catch (InvalidOperationException) { }
                catch (NullReferenceException) { }                      // MainModule while a process starts or ends
            try { Directory.Move(old, old + ".old"); TryDelete(old + ".old"); }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }
    }

    sealed class Release { public string Version, Url, Hash; }

    // The newest release if it is newer than this program, else null.
    static Release Newer()
    {
        ServicePointManager.SecurityProtocol |= (SecurityProtocolType)3072;         // TLS 1.2, which .NET does not offer by itself here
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
            if ((string)asset["name"] == "Live-Stats-Dashboard.exe" && hash.StartsWith("sha256:"))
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

    // Puts the new program in the place of this one, whatever its name is there, and starts it. It ends the old dashboard, see Replace().
    // Without a newer release this program is the new one already, and that dashboard is older.
    static void Update(Release release, int dashboard, string line)
    {
        try
        {
            Environment.CurrentDirectory = Path.GetDirectoryName(Self);              // not in the unpacked old program, which is to be removed
            if (release == null)
            {
                Start(dashboard, line);
                return;
            }
            Remove(Fresh);
            using (WebResponse answer = Get(release.Url))
            using (FileStream file = File.Create(Fresh))
            {
                File.SetAttributes(Fresh, FileAttributes.Hidden);                   // many keep the program on their desktop
                answer.GetResponseStream().CopyTo(file);
            }
            using (FileStream file = File.OpenRead(Fresh))
            using (SHA256 sha = SHA256.Create())
                if (BitConverter.ToString(sha.ComputeHash(file)).Replace("-", "").ToLowerInvariant() != release.Hash)
                    throw new Exception("the download has a wrong checksum");
            File.SetAttributes(Fresh, FileAttributes.Normal);
            Remove(Old);
            Retry(() => File.Move(Self, Old));                  // Windows lets a running program be renamed, but not overwritten
            try
            {
                Retry(() => File.Move(Fresh, Self));
                Start(dashboard, line);
            }
            catch
            {
                Remove(Self);
                Retry(() => File.Move(Old, Self));
                throw;
            }
            File.SetAttributes(Old, FileAttributes.Hidden);     // until the new program has removed it
        }
        catch
        {
            if (File.Exists(Self)) Remove(Fresh);
            throw;
        }
    }

    static void Start(int dashboard, string line)
    {
        if (Process.GetProcessById(dashboard).HasExited) throw new Exception("the dashboard was closed");           // or GetProcessById throws
        ProcessStartInfo start = new ProcessStartInfo(Self, line) { UseShellExecute = false };
        start.EnvironmentVariables["LIVE_STATS_UPDATED"] = "1";                     // the page is open already
        Process.Start(start).Dispose();
    }

    static void Remove(string file)
    {
        try { Retry(() => File.Delete(file)); }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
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

    static void TryDelete(string folder)
    {
        try { Directory.Delete(folder, true); }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
    }
}
