// ZeroDive.exe: starts ZeroDive from the folder it is in. Build it with launcher\build.cmd
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("ZeroDive")]
[assembly: AssemblyProduct("ZeroDive")]
[assembly: AssemblyDescription("Control this PC by voice")]
[assembly: AssemblyVersion("1.0.0.0")]

static class Program
{
    [STAThread]
    static int Main()
    {
        string home = AppDomain.CurrentDomain.BaseDirectory;
        string python = Path.Combine(home, @".venv\Scripts\pythonw.exe");
        if (!File.Exists(python) || !Directory.Exists(Path.Combine(home, "zerodive")))
        {
            MessageBox.Show("ZeroDive.exe has to stay in its own folder, next to the \"zerodive\" and \".venv\" folders.\n\n" +
                            "To start it from the desktop, make a shortcut instead: right-click ZeroDive.exe, Show more options, Send to, Desktop.",
                            "ZeroDive", MessageBoxButtons.OK, MessageBoxIcon.Information);
            return 1;
        }
        try
        {
            var start = new ProcessStartInfo(python, "-m zerodive") { WorkingDirectory = home, UseShellExecute = false };
            Process.Start(start);
            return 0;
        }
        catch (Exception e)
        {
            MessageBox.Show("ZeroDive could not start:\n\n" + e.Message, "ZeroDive", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
