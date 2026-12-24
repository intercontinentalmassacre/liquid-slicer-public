// SPDX-License-Identifier: AGPL-3.0-only
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

internal sealed class WslLauncher : Form
{
    private const string AppName = "Liquid Slicer";
    private const string RootfsName = "liquid-slicer-rootfs.tar.gz";
    private const string Editor = "/usr/local/bin/liquid-slicer";
    private static readonly string Wsl = Path.Combine(Environment.SystemDirectory, "wsl.exe");
    private readonly Label status = new Label { Dock = DockStyle.Fill, Text = "Проверка среды Windows…" };
    private bool finished;

    private sealed class Result
    {
        public int Code;
        public string Output, Error;
    }

    [STAThread]
    private static void Main(string[] args)
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new WslLauncher(args));
    }

    private WslLauncher(string[] args)
    {
        Text = AppName;
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        Font = new Font("Segoe UI", 10);
        AutoScaleMode = AutoScaleMode.Dpi;
        ClientSize = new Size(420, 105);
        StartPosition = FormStartPosition.CenterScreen;
        FormBorderStyle = FormBorderStyle.FixedDialog;
        ControlBox = false;
        Padding = new Padding(20, 20, 20, 18);
        var progress = new ProgressBar {
            Dock = DockStyle.Bottom, Style = ProgressBarStyle.Marquee, Height = 6,
            AccessibleName = "Запуск редактора"
        };
        Controls.Add(status);
        Controls.Add(progress);
        FormClosing += (sender, e) => { if (!finished && e.CloseReason == CloseReason.UserClosing) e.Cancel = true; };
        Shown += async (sender, e) =>
        {
            try
            {
                var report = new Progress<string>(message => status.Text = message);
                await Task.Run(() => Launch(args, report));
            }
            catch (Exception error)
            {
                Environment.ExitCode = 1;
                if (Visible)
                    MessageBox.Show(this, error.Message, AppName, MessageBoxButtons.OK, MessageBoxIcon.Error);
                else
                    MessageBox.Show(error.Message, AppName, MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
            finally
            {
                finished = true;
                Close();
            }
        };
    }

    private void Launch(string[] args, IProgress<string> report)
    {
        if (!File.Exists(Wsl))
            throw new InvalidOperationException("Для запуска нужен WSL 2 с WSLg. Включите WSL командой wsl --install --no-distribution, затем перезапустите Windows.");

        string[] paths = args.Select(Path.GetFullPath).ToArray();
        foreach (string path in paths)
            if (!File.Exists(path))
                throw new FileNotFoundException("Не удалось открыть файл. " + path);

        string image = ImageId();
        string distro = "Liquid-Slicer-" + image;
        string local = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), AppName);
        string installation = Path.Combine(local, "wsl", image);
        string distributionFiles = Path.Combine(installation, "rootfs");
        Directory.CreateDirectory(distributionFiles);
        string state = Path.Combine(local, "state");
        string documents = Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments);
        if (String.IsNullOrEmpty(documents)) documents = local;
        string output = Path.Combine(documents, AppName);
        Directory.CreateDirectory(state);
        Directory.CreateDirectory(output);

        report.Report("Подготовка среды WSL 2…");
        using (LockInstallation(Path.Combine(installation, "import.lock")))
        {
            int version = DistributionVersion(Run(new[] { "--list", "--verbose" }).Output, distro);
            string disk = Path.Combine(distributionFiles, "ext4.vhdx");
            if (version == 0)
            {
                if (File.Exists(disk))
                    throw new InvalidOperationException("Найден диск среды без регистрации WSL. Данные оставлены в " + disk);

                string archive = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, RootfsName);
                if (!File.Exists(archive))
                    throw new FileNotFoundException("Распакуйте комплект полностью. Рядом с приложением нужен " + RootfsName + ".");

                report.Report("Первый запуск. Установка Ubuntu из комплекта…");
                Require(Run(new[] { "--import", distro, distributionFiles, archive, "--version", "2" }),
                    "Не удалось импортировать среду WSL 2. Проверьте, что подсистема включена и обновлена.");
                version = DistributionVersion(Run(new[] { "--list", "--verbose" }).Output, distro);
            }
            if (version != 2 || !File.Exists(disk))
                throw new InvalidOperationException("Не удалось подтвердить, что " + distro + " — среда WSL 2 из этого комплекта.");
        }

        report.Report("Проверка графической среды WSLg…");
        Require(Run(InDistro(distro, "/usr/bin/test", "-S", "/mnt/wslg/runtime-dir/wayland-0")),
            "WSLg недоступен. Требуется Windows 10 версии 21H2 или новее либо Windows 11 с включённым WSLg. Обновите WSL командой wsl --update.");
        Require(Run(InDistro(distro, "/usr/bin/test", "-x", Editor)),
            "В среде WSL отсутствует редактор Liquid Slicer.");

        report.Report("Открытие редактора…");
        var command = new List<string>(InDistro(distro, "/usr/bin/env",
            "LIQUID_SLICER_STATE_DIR=" + LinuxPath(distro, state),
            "LIQUID_SLICER_OUTPUT_DIR=" + LinuxPath(distro, output),
            Editor));
        foreach (string path in paths)
        {
            string linux = LinuxPath(distro, path);
            Require(Run(InDistro(distro, "/usr/bin/test", "-r", linux)),
                "Среда WSL не может прочитать файл. " + path);
            command.Add(linux);
        }
        Require(Run(command, () => BeginInvoke(new Action(Hide))), "Не удалось запустить редактор Liquid Slicer.");
    }

    private static string ImageId()
    {
        using (var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("liquid-slicer-rootfs.id"))
        {
            if (stream == null)
                throw new InvalidDataException("Сборка не содержит идентификатор среды Liquid Slicer.");
            using (var reader = new StreamReader(stream))
            {
                string id = reader.ReadToEnd().Trim();
                if (!Regex.IsMatch(id, @"\A[A-Za-z0-9][A-Za-z0-9._-]{0,47}\z"))
                    throw new InvalidDataException("Сборка содержит неверный идентификатор среды Liquid Slicer.");
                return id;
            }
        }
    }

    private static FileStream LockInstallation(string path)
    {
        while (true)
        {
            try { return new FileStream(path, FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None); }
            catch (IOException error)
            {
                // Retry only sharing/lock violations, not disk or path errors.
                int code = error.HResult & 0xFFFF;
                if (code != 32 && code != 33) throw;
                Thread.Sleep(250);
            }
        }
    }

    private static int DistributionVersion(string list, string distro)
    {
        var entry = Regex.Match(list, @"(?m)^\s*\*?\s*" + Regex.Escape(distro) + @"[ \t]+[^\r\n]*[ \t]+([12])[ \t\r]*$",
            RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
        return entry.Success ? entry.Groups[1].Value[0] - '0' : 0;
    }

    private static string[] InDistro(string distro, params string[] command)
    {
        return new[] { "--distribution", distro, "--user", "liquid", "--cd", "~", "--exec" }.Concat(command).ToArray();
    }

    private static string LinuxPath(string distro, string path)
    {
        var translated = Run(InDistro(distro, "/usr/bin/wslpath", "-a", "-u", path));
        Require(translated, "Не удалось передать Windows-путь в WSL. " + path);
        string result = translated.Output.TrimEnd('\r', '\n');
        if (!result.StartsWith("/", StringComparison.Ordinal) || result.Contains("\n") || result.Contains("\r"))
            throw new InvalidDataException("WSL вернул неверный путь для " + path);
        return result;
    }

    private static void Require(Result result, string message)
    {
        if (result.Code == 0) return;
        string details = (result.Error.Trim() + "\n" + result.Output.Trim()).Trim();
        if (details.Length > 2400) details = details.Substring(details.Length - 2400);
        throw new InvalidOperationException(details.Length == 0 ? message : message + "\n\n" + details);
    }

    private static Result Run(IEnumerable<string> args, Action started = null)
    {
        using (var process = Process.Start(new ProcessStartInfo {
            FileName = Wsl, Arguments = String.Join(" ", args.Select(Quote)),
            UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardOutput = true, RedirectStandardError = true
        }))
        using (var output = new MemoryStream())
        using (var error = new MemoryStream())
        {
            var stdout = process.StandardOutput.BaseStream.CopyToAsync(output);
            var stderr = process.StandardError.BaseStream.CopyToAsync(error);
            if (started != null && !process.WaitForExit(1500)) started();
            process.WaitForExit();
            Task.WaitAll(stdout, stderr);
            return new Result { Code = process.ExitCode, Output = Decode(output.ToArray()), Error = Decode(error.ToArray()) };
        }
    }

    private static string Decode(byte[] bytes)
    {
        // WSL management output is UTF-16LE and Linux application output is UTF-8.
        if (bytes.Length >= 2 && bytes[0] == 255 && bytes[1] == 254)
            return Encoding.Unicode.GetString(bytes, 2, bytes.Length - 2);
        if (bytes.Length % 2 == 0 && bytes.Any(value => value == 0))
            return Encoding.Unicode.GetString(bytes);
        return Encoding.UTF8.GetString(bytes).TrimStart('\uFEFF');
    }

    private static string Quote(string value)
    {
        // Escape backslashes before quotes and at the end for Windows argv parsing.
        var result = new StringBuilder("\"");
        int backslashes = 0;
        foreach (char c in value)
        {
            if (c == '\\') backslashes++;
            else
            {
                result.Append('\\', c == '"' ? 2 * backslashes + 1 : backslashes);
                result.Append(c);
                backslashes = 0;
            }
        }
        return result.Append('\\', 2 * backslashes).Append('"').ToString();
    }
}
