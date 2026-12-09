using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Text;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("MKB 本地AI文件助手 安装程序")]
[assembly: AssemblyDescription("MKB 本地AI文件助手 安装程序")]
[assembly: AssemblyProduct("MKB")]
[assembly: AssemblyVersion("0.1.2.0")]
[assembly: AssemblyFileVersion("0.1.2.0")]

namespace MkbSetup
{
    internal static class Program
    {
        [STAThread]
        private static int Main(string[] args)
        {
            // UI 预览模式：只显示安装界面，不执行安装（打包脚本自检用）。
            if (Array.IndexOf(args, "--ui-preview") >= 0)
            {
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Application.Run(new InstallerForm());
                return 0;
            }
            bool silent = Array.IndexOf(args, "--silent") >= 0;
            if (silent)
            {
                try
                {
                    // 静默安装（-InstallDir "路径" 命令行可选）：保持默认目录行为
                    string silentDir = "";
                    int dirIndex = Array.IndexOf(args, "-InstallDir");
                    if (dirIndex >= 0 && dirIndex + 1 < args.Length)
                    {
                        silentDir = args[dirIndex + 1];
                    }
                    // 静默安装不能弹 UAC（防火墙那一步会没人点，安装永远卡住），
                    // 用环境变量告诉 install.ps1 这次是无人值守安装。
                    Installer.SilentMode = true;
                    Installer.Run(null, silentDir);
                    return 0;
                }
                catch (Exception ex)
                {
                    try
                    {
                        File.WriteAllText(Installer.ErrorLogPath, ex.ToString(), Encoding.UTF8);
                    }
                    catch
                    {
                    }
                    return 1;
                }
            }

            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new InstallerForm());
            return 0;
        }
    }

    internal interface ISetupProgress
    {
        void Report(long done, long total);
        void Status(string text);
        void ScriptStep(int step, string text);
    }

    internal static class Installer
    {
        // --silent 时置 true：install.ps1 靠它跳过需要用户点「是」的 UAC 步骤。
        internal static bool SilentMode;

        public static string LogPath
        {
            get { return Path.Combine(Path.GetTempPath(), "mkb-install.log"); }
        }

        public static string ErrorLogPath
        {
            get { return Path.Combine(Path.GetTempPath(), "mkb-install-error.log"); }
        }

        public static void Run(ISetupProgress progress, string installDir)
        {
            // 升级安装时模型可能正被 llama-server 占用，先停掉旧实例再覆盖文件。
            StopRunningInstances();

            string exePath = Application.ExecutablePath;
            long zipLength;
            long zipStart = FindPayload(exePath, out zipLength);

            string tempDir = Path.Combine(Path.GetTempPath(), "MKB-setup-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(tempDir);
            string appDataRoot = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
                "com.mkb.desktop");

            try
            {
                if (progress != null)
                {
                    progress.Status("正在解压安装文件…");
                }

                using (FileStream file = new FileStream(exePath, FileMode.Open, FileAccess.Read, FileShare.Read))
                using (SubStream sub = new SubStream(file, zipStart, zipLength))
                using (ZipArchive archive = new ZipArchive(sub, ZipArchiveMode.Read))
                {
                    long total = 0;
                    foreach (ZipArchiveEntry entry in archive.Entries)
                    {
                        if (!string.IsNullOrEmpty(entry.Name))
                        {
                            total += entry.Length;
                        }
                    }

                    long done = 0;
                    foreach (ZipArchiveEntry entry in archive.Entries)
                    {
                        string name = entry.FullName.Replace('/', '\\');
                        if (name.Length == 0 || name.Contains(".."))
                        {
                            continue;
                        }

                        bool model = name.StartsWith("model-bundle\\", StringComparison.OrdinalIgnoreCase);
                        string root = model ? appDataRoot : tempDir;
                        string target = Path.Combine(root, name);

                        if (string.IsNullOrEmpty(entry.Name))
                        {
                            Directory.CreateDirectory(target);
                            continue;
                        }

                        string parent = Path.GetDirectoryName(target);
                        if (!string.IsNullOrEmpty(parent))
                        {
                            Directory.CreateDirectory(parent);
                        }

                        using (Stream input = entry.Open())
                        using (FileStream output = new FileStream(target, FileMode.Create, FileAccess.Write, FileShare.None))
                        {
                            byte[] buffer = new byte[128 * 1024];
                            int read;
                            while ((read = input.Read(buffer, 0, buffer.Length)) > 0)
                            {
                                output.Write(buffer, 0, read);
                                done += read;
                                if (progress != null && total > 0)
                                {
                                    progress.Report(done, total);
                                }
                            }
                        }
                    }
                }

                if (progress != null)
                {
                    progress.Status("正在创建快捷方式…");
                }

                RunInstallScript(tempDir, installDir, progress);
            }
            finally
            {
                try
                {
                    Directory.Delete(tempDir, true);
                }
                catch
                {
                }
            }
        }

        private static string StepText(int step)
        {
            switch (step)
            {
                case 1: return "正在停止正在运行的 MKB…";
                case 2: return "正在安装程序文件…";
                case 3: return "正在放行局域网访问…（如弹出确认框请点「是」）";
                case 4: return "正在复制本地 AI 模型…（轻量版自动跳过）";
                case 5: return "正在创建卸载入口…";
                case 6: return "正在注册卸载信息…";
                case 7: return "正在注册资源管理器右键菜单…";
                case 8: return "正在启动 MKB…（首次启动约需 1-2 分钟）";
                default: return "正在安装…";
            }
        }

        private static void StopRunningInstances()
        {
            string[] names = new string[] { "mkb-service", "llama-server" };
            foreach (string name in names)
            {
                foreach (Process process in Process.GetProcessesByName(name))
                {
                    try
                    {
                        process.Kill();
                        process.WaitForExit(5000);
                    }
                    catch
                    {
                    }
                }
            }
            Thread.Sleep(800);
        }

        private static void RunInstallScript(string tempDir, string installDir, ISetupProgress progress)
        {
            string script = Path.Combine(tempDir, "install.ps1");
            if (!File.Exists(script))
            {
                throw new InvalidOperationException("安装包不完整：缺少 install.ps1");
            }

            string powershell = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.System),
                @"WindowsPowerShell\v1.0\powershell.exe");
            string arguments = "-NoProfile -ExecutionPolicy Bypass -File \"" + script + "\" -NoPause -SkipModels";
            if (!string.IsNullOrEmpty(installDir))
            {
                arguments += " -InstallDir \"" + installDir + "\"";
            }

            ProcessStartInfo info = new ProcessStartInfo(powershell, arguments);
            info.UseShellExecute = false;
            info.CreateNoWindow = true;
            if (SilentMode)
            {
                info.EnvironmentVariables["MKB_INSTALL_SILENT"] = "1";
            }
            info.RedirectStandardOutput = true;
            info.RedirectStandardError = true;
            info.WorkingDirectory = tempDir;

            StringBuilder output = new StringBuilder();
            using (Process process = new Process())
            {
                process.StartInfo = info;
                process.OutputDataReceived += delegate(object sender, DataReceivedEventArgs e)
                {
                    if (e.Data == null)
                    {
                        return;
                    }
                    output.AppendLine(e.Data);
                    // install.ps1 的步骤行形如「[3/8] Allowing MKB ...」：
                    // 映射到进度条 70%~100% 区间，状态行显示中文说明。
                    var stepMatch = System.Text.RegularExpressions.Regex.Match(e.Data, @"^\[(\d)/8\]\s*(.*)$");
                    if (stepMatch.Success && progress != null)
                    {
                        int step;
                        if (int.TryParse(stepMatch.Groups[1].Value, out step))
                        {
                            progress.ScriptStep(step, StepText(step));
                        }
                    }
                };
                process.ErrorDataReceived += delegate(object sender, DataReceivedEventArgs e)
                {
                    if (e.Data != null)
                    {
                        output.AppendLine(e.Data);
                    }
                };
                process.Start();
                process.BeginOutputReadLine();
                process.BeginErrorReadLine();
                if (!process.WaitForExit(300000))
                {
                    try
                    {
                        process.Kill();
                    }
                    catch
                    {
                    }
                    throw new InvalidOperationException("安装脚本超时（5 分钟）。日志：" + LogPath);
                }
                process.WaitForExit();
                File.WriteAllText(LogPath, output.ToString(), Encoding.UTF8);

                if (process.ExitCode != 0)
                {
                    throw new InvalidOperationException(
                        "安装脚本执行失败（退出码 " + process.ExitCode + "）。日志：" + LogPath);
                }
            }
        }

        private static long FindPayload(string path, out long zipLength)
        {
            // 安装包 = 安装器 + zip + 16 字节页脚。
            // 不用 EOCD 计算偏移：大于 2GB 的 zip 会带 ZIP64 结构，直接读页脚最稳。
            const string magic = "MKBZIP01";
            const int footerSize = 16;

            using (FileStream file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read))
            {
                long length = file.Length;
                if (length < footerSize)
                {
                    throw new InvalidOperationException("安装包损坏：文件太小。");
                }

                byte[] footer = new byte[footerSize];
                file.Seek(length - footerSize, SeekOrigin.Begin);
                int read = file.Read(footer, 0, footerSize);
                if (read != footerSize || Encoding.ASCII.GetString(footer, 0, 8) != magic)
                {
                    throw new InvalidOperationException("安装包损坏：找不到内置数据。");
                }

                zipLength = BitConverter.ToInt64(footer, 8);
                long start = length - footerSize - zipLength;
                if (zipLength <= 0 || start < 0)
                {
                    throw new InvalidOperationException("安装包损坏：内置数据长度异常。");
                }

                return start;
            }
        }
    }

    internal sealed class InstallerForm : Form, ISetupProgress
    {
        private readonly Label statusLabel;
        private readonly ProgressBar progressBar;
        private readonly Button installButton;
        private readonly Button cancelButton;
        private TextBox dirBox;
        private int lastValue = -1;

        public InstallerForm()
        {
            Text = "MKB 安装程序";
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            MinimizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            ClientSize = new Size(520, 260);
            BackColor = Color.White;
            Font = new Font("Microsoft YaHei UI", 9F, FontStyle.Regular, GraphicsUnit.Point);

            try
            {
                Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            }
            catch
            {
            }

            PictureBox iconBox = new PictureBox();
            iconBox.Location = new Point(24, 24);
            iconBox.Size = new Size(48, 48);
            iconBox.SizeMode = PictureBoxSizeMode.Zoom;
            try
            {
                iconBox.Image = Icon.ExtractAssociatedIcon(Application.ExecutablePath).ToBitmap();
            }
            catch
            {
            }
            Controls.Add(iconBox);

            string title = "MKB 本地AI文件助手";
            string subtitle = "安装到当前用户，不会影响其他软件；已完成本地 AI 模型。";

            Label titleLabel = new Label();
            titleLabel.AutoSize = true;
            titleLabel.Font = new Font("Microsoft YaHei UI", 14F, FontStyle.Bold, GraphicsUnit.Point);
            titleLabel.ForeColor = Color.FromArgb(15, 23, 42);
            titleLabel.Location = new Point(88, 26);
            titleLabel.Text = title;
            Controls.Add(titleLabel);

            Label subtitleLabel = new Label();
            subtitleLabel.AutoSize = false;
            subtitleLabel.Size = new Size(400, 44);
            subtitleLabel.Location = new Point(88, 58);
            subtitleLabel.ForeColor = Color.FromArgb(71, 85, 105);
            subtitleLabel.Text = subtitle;
            Controls.Add(subtitleLabel);

            Label dirLabel = new Label();
            dirLabel.AutoSize = true;
            dirLabel.Location = new Point(30, 122);
            dirLabel.ForeColor = Color.FromArgb(51, 65, 85);
            dirLabel.Text = "安装到：";
            Controls.Add(dirLabel);

            dirBox = new TextBox();
            dirBox.Location = new Point(92, 118);
            dirBox.Size = new Size(330, 26);
            try
            {
                dirBox.Text = Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "MKB");
            }
            catch
            {
                dirBox.Text = "";
            }
            Controls.Add(dirBox);

            Button browseButton = new Button();
            browseButton.Text = "浏览…";
            browseButton.Size = new Size(72, 26);
            browseButton.Location = new Point(428, 117);
            browseButton.Click += delegate { BrowseFolder(); };
            Controls.Add(browseButton);

            statusLabel = new Label();
            statusLabel.AutoSize = false;
            statusLabel.Size = new Size(470, 24);
            statusLabel.Location = new Point(30, 158);
            statusLabel.ForeColor = Color.FromArgb(51, 65, 85);
            statusLabel.Text = "点击「安装」开始。";
            Controls.Add(statusLabel);

            progressBar = new ProgressBar();
            progressBar.Location = new Point(30, 190);
            progressBar.Size = new Size(470, 14);
            progressBar.Minimum = 0;
            progressBar.Maximum = 1000;
            Controls.Add(progressBar);

            installButton = new Button();
            installButton.Text = "安装";
            installButton.Size = new Size(110, 34);
            installButton.Location = new Point(262, 226);
            installButton.BackColor = Color.FromArgb(0, 122, 255);
            installButton.ForeColor = Color.White;
            installButton.FlatStyle = FlatStyle.Flat;
            installButton.FlatAppearance.BorderSize = 0;
            installButton.Click += delegate { StartInstall(); };
            Controls.Add(installButton);

            cancelButton = new Button();
            cancelButton.Text = "退出";
            cancelButton.Size = new Size(110, 34);
            cancelButton.Location = new Point(384, 226);
            cancelButton.Click += delegate { Close(); };
            Controls.Add(cancelButton);

            AcceptButton = installButton;
            CancelButton = cancelButton;
        }

        private void BrowseFolder()
        {
            using (FolderBrowserDialog dialog = new FolderBrowserDialog())
            {
                dialog.Description = "选择 MKB 的安装目录";
                dialog.ShowNewFolderButton = true;
                try
                {
                    if (!string.IsNullOrEmpty(dirBox.Text) && Directory.Exists(dirBox.Text))
                    {
                        dialog.SelectedPath = dirBox.Text;
                    }
                }
                catch
                {
                }
                if (dialog.ShowDialog(this) == DialogResult.OK)
                {
                    dirBox.Text = dialog.SelectedPath;
                }
            }
        }

        private void StartInstall()
        {
            string installDir = (dirBox != null && dirBox.Text != null) ? dirBox.Text.Trim() : "";
            if (installDir.Length == 0)
            {
                MessageBox.Show(this, "请填写安装目录。", "MKB",
                    MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return;
            }
            if (!Path.IsPathRooted(installDir) || installDir.IndexOf(':') != 1)
            {
                MessageBox.Show(this, "安装目录需要是本机绝对路径，例如 D:\\MKB。", "MKB",
                    MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return;
            }
            installButton.Enabled = false;
            cancelButton.Enabled = false;
            statusLabel.Text = "正在准备安装…";

            Thread thread = new Thread(delegate()
            {
                try
                {
                    Installer.Run(this, installDir);
                    BeginInvoke(new Action(OnInstalled));
                }
                catch (Exception ex)
                {
                    string message = ex.Message + Environment.NewLine + Environment.NewLine +
                        "详细日志：" + Installer.ErrorLogPath;
                    BeginInvoke(new Action(delegate { OnFailed(message); }));
                }
            });
            thread.IsBackground = true;
            thread.Start();
        }

        private void OnInstalled()
        {
            statusLabel.Text = "安装完成。";
            progressBar.Value = progressBar.Maximum;
            MessageBox.Show(this, "MKB 安装完成，已为你打开。", "MKB",
                MessageBoxButtons.OK, MessageBoxIcon.Information);
            Close();
        }

        private void OnFailed(string message)
        {
            statusLabel.Text = "安装失败。";
            installButton.Enabled = true;
            cancelButton.Enabled = true;
            MessageBox.Show(this, message, "MKB 安装失败",
                MessageBoxButtons.OK, MessageBoxIcon.Error);
        }

        public void Report(long done, long total)
        {
            if (total <= 0)
            {
                return;
            }

            // 解压只占进度条前 70%：后 30% 留给 install.ps1 的 8 个步骤
            int value = (int)(done * 700 / total);
            if (value == lastValue)
            {
                return;
            }
            lastValue = value;
            if (IsHandleCreated)
            {
                BeginInvoke(new Action(delegate
                {
                    progressBar.Value = Math.Min(progressBar.Maximum, Math.Max(0, value));
                }));
            }
        }

        public void Status(string text)
        {
            if (IsHandleCreated)
            {
                BeginInvoke(new Action(delegate { statusLabel.Text = text; }));
            }
        }

        // install.ps1 的 [N/8] 步骤：进度条映射到 70% ~ 96%（完成时到 100%）
        public void ScriptStep(int step, string text)
        {
            step = Math.Min(8, Math.Max(1, step));
            int value = 700 + (step - 1) * 300 / 8;
            if (IsHandleCreated)
            {
                BeginInvoke(new Action(delegate
                {
                    progressBar.Value = Math.Min(progressBar.Maximum, Math.Max(0, value));
                    statusLabel.Text = text;
                }));
            }
        }
    }

    internal sealed class SubStream : Stream
    {
        private readonly Stream inner;
        private readonly long start;
        private readonly long length;
        private long position;

        public SubStream(Stream inner, long start, long length)
        {
            this.inner = inner;
            this.start = start;
            this.length = length;
        }

        public override bool CanRead
        {
            get { return true; }
        }

        public override bool CanSeek
        {
            get { return true; }
        }

        public override bool CanWrite
        {
            get { return false; }
        }

        public override long Length
        {
            get { return length; }
        }

        public override long Position
        {
            get { return position; }
            set { position = value; }
        }

        public override void Flush()
        {
        }

        public override int Read(byte[] buffer, int offset, int count)
        {
            if (position >= length)
            {
                return 0;
            }

            inner.Position = start + position;
            int toRead = (int)Math.Min(count, length - position);
            int read = inner.Read(buffer, offset, toRead);
            position += read;
            return read;
        }

        public override long Seek(long offset, SeekOrigin origin)
        {
            long next;
            if (origin == SeekOrigin.Begin)
            {
                next = offset;
            }
            else if (origin == SeekOrigin.Current)
            {
                next = position + offset;
            }
            else
            {
                next = length + offset;
            }

            if (next < 0 || next > length)
            {
                throw new IOException("Seek out of range");
            }

            position = next;
            return position;
        }

        public override void SetLength(long value)
        {
            throw new NotSupportedException();
        }

        public override void Write(byte[] buffer, int offset, int count)
        {
            throw new NotSupportedException();
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing)
            {
                inner.Dispose();
            }
            base.Dispose(disposing);
        }
    }
}