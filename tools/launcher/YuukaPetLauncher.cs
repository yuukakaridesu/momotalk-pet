using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Text;
using System.Threading;
using System.Windows.Forms;

namespace YuukaPetLauncher
{
    static class Program
    {
        private const int Port = 18765;
        private const string BaseUrl = "http://127.0.0.1:18765/";

        [STAThread]
        static int Main(string[] args)
        {
            string repoDir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
            string protoDir = Path.Combine(repoDir, "shell", "prototype");
            string serverPy = Path.Combine(protoDir, "server.py");
            string electronDir = Path.Combine(protoDir, "electron");
            string electronExe = Path.Combine(electronDir, "dist", "electron.exe");
            string pythonExe = @"D:\dev\venvs\gsv\Scripts\python.exe";
            if (!File.Exists(pythonExe))
            {
                pythonExe = @"D:\dev\Python311\python.exe";
            }

            if (!File.Exists(pythonExe))
            {
                MessageBox.Show("找不到 Python：\n" + pythonExe, "Yuuka Pet", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            }
            if (!File.Exists(electronExe))
            {
                MessageBox.Show("找不到 Electron：\n" + electronExe, "Yuuka Pet", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            }
            if (!File.Exists(serverPy))
            {
                MessageBox.Show("找不到后端脚本：\n" + serverPy, "Yuuka Pet", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            }

            Process serverProc = null;
            bool startedServer = false;

            try
            {
                if (!IsYuukaServerRunning())
                {
                    string logDir = Path.Combine(repoDir, "core", "data");
                    Directory.CreateDirectory(logDir);
                    string logPath = Path.Combine(logDir, "server.log");

                    var psi = new ProcessStartInfo
                    {
                        FileName = pythonExe,
                        Arguments = string.Format("\"{0}\" --port {1}", serverPy, Port),
                        WorkingDirectory = protoDir,
                        UseShellExecute = false,
                        CreateNoWindow = true,
                        RedirectStandardOutput = true,
                        RedirectStandardError = true,
                    };
                    psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
                    psi.EnvironmentVariables["PYTHONUTF8"] = "1";

                    serverProc = new Process { StartInfo = psi };
                    StreamWriter logWriter = new StreamWriter(logPath, false, new UTF8Encoding(false)) { AutoFlush = true };
                    serverProc.OutputDataReceived += (s, e) => { if (e.Data != null) { try { logWriter.WriteLine(e.Data); } catch { } } };
                    serverProc.ErrorDataReceived += (s, e) => { if (e.Data != null) { try { logWriter.WriteLine("[err] " + e.Data); } catch { } } };

                    serverProc.Start();
                    serverProc.BeginOutputReadLine();
                    serverProc.BeginErrorReadLine();
                    startedServer = true;

                    // Wait up to 6s for HTTP port to start listening (page handles model warm-up)
                    for (int i = 0; i < 30; i++)
                    {
                        if (serverProc.HasExited || IsYuukaServerRunning()) break;
                        Thread.Sleep(200);
                    }
                }

                var ePsi = new ProcessStartInfo
                {
                    FileName = electronExe,
                    Arguments = string.Format("\"{0}\"", electronDir),
                    WorkingDirectory = electronDir,
                    UseShellExecute = false,
                    CreateNoWindow = true,
                };
                ePsi.EnvironmentVariables.Remove("ELECTRON_RUN_AS_NODE");
                ePsi.EnvironmentVariables["ELECTRON_DISABLE_SECURITY_WARNINGS"] = "1";
                ePsi.EnvironmentVariables["YUUKA_URL"] = BaseUrl;

                using (var electronProc = Process.Start(ePsi))
                {
                    if (electronProc != null)
                    {
                        electronProc.WaitForExit();
                    }
                }
            }
            catch (Exception ex)
            {
                MessageBox.Show("启动失败：\n" + ex.Message, "Yuuka Pet", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            }
            finally
            {
                if (startedServer && serverProc != null && !serverProc.HasExited)
                {
                    KillProcessTree(serverProc.Id);
                }
            }

            return 0;
        }

        private static bool IsYuukaServerRunning()
        {
            try
            {
                var req = (HttpWebRequest)WebRequest.Create(BaseUrl + "api/health");
                req.Timeout = 1000;
                req.Method = "GET";
                using (var resp = (HttpWebResponse)req.GetResponse())
                using (var sr = new StreamReader(resp.GetResponseStream(), Encoding.UTF8))
                {
                    string body = sr.ReadToEnd();
                    return resp.StatusCode == HttpStatusCode.OK && body.Contains("yuuka-pet");
                }
            }
            catch
            {
                return false;
            }
        }

        private static void KillProcessTree(int pid)
        {
            try
            {
                var psi = new ProcessStartInfo
                {
                    FileName = "taskkill",
                    Arguments = string.Format("/PID {0} /T /F", pid),
                    UseShellExecute = false,
                    CreateNoWindow = true,
                };
                using (var p = Process.Start(psi))
                {
                    if (p != null) p.WaitForExit(3000);
                }
            }
            catch { }
        }
    }
}
