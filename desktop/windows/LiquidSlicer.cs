// SPDX-License-Identifier: AGPL-3.0-only
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;

internal sealed class LiquidSlicer : Form
{
    public sealed class Printer
    {
        public string Id;
        public string name { get; set; }
        public string format { get; set; }
        public decimal[] bed { get; set; }
        public override string ToString() { return name; }
    }

    private static readonly string Engine =
        Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "liquid-slicer-engine.exe");
    private static readonly CultureInfo Invariant = CultureInfo.InvariantCulture;
    private static readonly JavaScriptSerializer Json = new JavaScriptSerializer();
    private readonly TextBox modelPath = new TextBox { ReadOnly = true, Dock = DockStyle.Fill };
    private readonly ComboBox printer = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, Dock = DockStyle.Fill };
    private readonly Label printerDetails = LabelFor("");
    private readonly NumericUpDown layer = Number(0.01m, 0.20m, 0.05m, 2);
    private readonly NumericUpDown normal = Number(1, 120, 2.5m, 1);
    private readonly NumericUpDown bottom = Number(1, 300, 45, 1);
    private readonly NumericUpDown bottomLayers = Number(1, 100, 6, 0);
    private readonly CheckBox supports = new CheckBox { Text = "Автоматические опоры", AutoSize = true };
    private readonly Button slice = ButtonFor("Нарезать и сохранить…");
    private readonly Button cancel = ButtonFor("Отменить");
    private readonly Button showFile = ButtonFor("Показать в папке");
    private readonly ProgressBar progress = new ProgressBar { Dock = DockStyle.Fill, Style = ProgressBarStyle.Marquee };
    private readonly TextBox status = new TextBox { ReadOnly = true, Multiline = true, BorderStyle = BorderStyle.None, Dock = DockStyle.Fill, BackColor = SystemColors.Window };
    private readonly TabControl tabs = new TabControl { Dock = DockStyle.Fill };
    private readonly TabPage prepare = new TabPage("Подготовка");
    private readonly TabPage masks = new TabPage("Слои принтера");
    private readonly PictureBox image = new PictureBox { Dock = DockStyle.Fill, SizeMode = PictureBoxSizeMode.Zoom, BackColor = Color.FromArgb(27, 26, 25), AccessibleName = "Маска выбранного слоя" };
    private readonly NumericUpDown selectedLayer = Number(1, 1, 1, 0);
    private readonly Button showLayer = ButtonFor("Показать слой");
    private readonly Label maskDetails = LabelFor("Откройте готовое задание или нарежьте модель.");
    private TableLayoutPanel settings;
    private Process active;
    private bool busy, cancelled, closeWhenDone;
    private string outputFile, maskFile, maskCodec;
    private decimal[][] layerTable;

    [STAThread]
    private static void Main(string[] args)
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        try
        {
            Application.Run(new LiquidSlicer(args.FirstOrDefault()));
        }
        catch (Exception error)
        {
            MessageBox.Show(error.Message, "Liquid Slicer", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }

    private LiquidSlicer(string initialPath)
    {
        Text = "Liquid Slicer";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        Font = new Font("Segoe UI", 10);
        AutoScaleMode = AutoScaleMode.Dpi;
        ClientSize = new Size(680, 610);
        MinimumSize = new Size(560, 610);
        StartPosition = FormStartPosition.CenterScreen;
        KeyPreview = true;
        AllowDrop = true;
        DragEnter += (sender, e) =>
        {
            if (!busy && e.Data.GetDataPresent(DataFormats.FileDrop))
                e.Effect = DragDropEffects.Copy;
        };
        DragDrop += (sender, e) =>
        {
            var files = (string[])e.Data.GetData(DataFormats.FileDrop);
            if (!busy && files.Length == 1)
            {
                if (CodecFor(files[0]) != null)
                    OpenMasks(files[0]);
                else
                    SelectModel(files[0]);
            }
        };
        KeyDown += (sender, e) =>
        {
            if (!busy && e.Control && e.KeyCode == Keys.O)
            {
                if (tabs.SelectedTab == masks) ChooseMasks();
                else ChooseModel();
                e.SuppressKeyPress = true;
            }
        };
        FormClosing += (sender, e) =>
        {
            if (!busy) return;
            e.Cancel = true;
            closeWhenDone = true;
            CancelOperation();
        };
        FormClosed += (sender, e) => ClearImage();

        var root = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 2 };
        root.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        Controls.Add(root);
        tabs.TabPages.AddRange(new[] { prepare, masks });
        root.Controls.Add(tabs, 0, 0);
        BuildPrepare();
        BuildMasks();

        var footer = new TableLayoutPanel { Dock = DockStyle.Fill, AutoSize = true, ColumnCount = 2, Padding = new Padding(12, 4, 12, 8), BackColor = SystemColors.Window };
        footer.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        footer.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        status.AccessibleName = "Состояние задания";
        status.ScrollBars = ScrollBars.Vertical;
        status.Height = 45;
        footer.Controls.Add(status, 0, 0);
        cancel.Click += (sender, e) => CancelOperation();
        footer.Controls.Add(cancel, 1, 0);
        progress.Height = 4;
        footer.Controls.Add(progress, 0, 1);
        footer.SetColumnSpan(progress, 2);
        root.Controls.Add(footer, 0, 1);

        using (var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("printers.json"))
        using (var reader = new StreamReader(stream))
        {
            var catalog = Json.Deserialize<Dictionary<string, Printer>>(reader.ReadToEnd());
            foreach (var item in catalog.OrderBy(p => p.Value.name))
            {
                item.Value.Id = item.Key;
                item.Value.format = item.Value.format ?? "ctb";
                printer.Items.Add(item.Value);
            }
        }
        printer.SelectedItem = printer.Items.Cast<Printer>().First(p => p.Id == "mars5-ultra");
        SetBusy(false);
        SetStatus(File.Exists(Engine) ? "Откройте STL-модель для нарезки." : "Рядом с приложением не найден liquid-slicer-engine.exe.");
        if (!String.IsNullOrEmpty(initialPath))
            Shown += (sender, e) =>
            {
                if (CodecFor(initialPath) != null) OpenMasks(initialPath);
                else SelectModel(initialPath);
            };
    }

    private void BuildPrepare()
    {
        settings = new TableLayoutPanel { Dock = DockStyle.Fill, AutoScroll = true, Padding = new Padding(20, 12, 20, 10), ColumnCount = 2 };
        settings.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        settings.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        prepare.Controls.Add(settings);
        FullRow(settings, Heading("Модель"));
        var modelRow = new TableLayoutPanel { AutoSize = true, Dock = DockStyle.Fill, ColumnCount = 2, Margin = Padding.Empty };
        modelRow.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        modelRow.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        modelPath.AccessibleName = "Путь к STL-модели";
        modelPath.Anchor = AnchorStyles.Left | AnchorStyles.Right;
        modelRow.Controls.Add(modelPath, 0, 0);
        var openModel = ButtonFor("Открыть STL…");
        openModel.Click += (sender, e) => ChooseModel();
        modelRow.Controls.Add(openModel, 1, 0);
        FullRow(settings, modelRow);
        FullRow(settings, Heading("Принтер"));
        printer.AccessibleName = "Принтер";
        printer.SelectedIndexChanged += (sender, e) =>
        {
            var p = (Printer)printer.SelectedItem;
            if (p != null)
                printerDetails.Text = String.Join(" × ", p.bed.Select(x => x.ToString("0.##"))) + " мм  ·  ." + p.format;
        };
        FullRow(settings, printer);
        FullRow(settings, printerDetails);
        FullRow(settings, Heading("Параметры печати"));
        Field("Высота слоя, мм", layer);
        Field("Основная экспозиция, с", normal);
        Field("Нижняя экспозиция, с", bottom);
        Field("Нижние слои", bottomLayers);
        FullRow(settings, supports);
        var actions = new FlowLayoutPanel { AutoSize = true, Dock = DockStyle.Fill, Margin = new Padding(0, 10, 0, 0) };
        if (!SystemInformation.HighContrast)
        {
            slice.FlatStyle = FlatStyle.Flat;
            slice.FlatAppearance.BorderColor = Color.FromArgb(164, 47, 11);
            slice.BackColor = Color.FromArgb(195, 65, 19);
            slice.ForeColor = Color.White;
            slice.EnabledChanged += (sender, e) =>
            {
                slice.BackColor = slice.Enabled ? Color.FromArgb(195, 65, 19) : SystemColors.Control;
                slice.ForeColor = slice.Enabled ? Color.White : SystemColors.GrayText;
                slice.FlatAppearance.BorderColor = slice.Enabled ? Color.FromArgb(164, 47, 11) : SystemColors.ControlDark;
            };
        }
        slice.Click += (sender, e) => Slice();
        showFile.Click += (sender, e) =>
        {
            try { Process.Start("explorer.exe", "/select," + Quote(outputFile)); }
            catch (Exception error) { SetStatus("Не удалось открыть папку. " + error.Message); }
        };
        actions.Controls.Add(slice);
        actions.Controls.Add(showFile);
        FullRow(settings, actions);
    }

    private void BuildMasks()
    {
        var layout = new TableLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(12), ColumnCount = 1, RowCount = 3 };
        layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        masks.Controls.Add(layout);
        var toolbar = new FlowLayoutPanel { AutoSize = true, Dock = DockStyle.Fill };
        var openMasks = ButtonFor("Открыть задание…");
        openMasks.Click += (sender, e) => ChooseMasks();
        selectedLayer.AccessibleName = "Номер слоя";
        selectedLayer.KeyDown += (sender, e) =>
        {
            if (!busy && e.KeyCode == Keys.Enter)
            {
                ShowSelectedLayer();
                e.SuppressKeyPress = true;
            }
        };
        showLayer.Click += (sender, e) => ShowSelectedLayer();
        toolbar.Controls.Add(openMasks);
        toolbar.Controls.Add(new Label { Text = "Слой", AutoSize = true, Margin = new Padding(12, 9, 0, 0) });
        toolbar.Controls.Add(selectedLayer);
        toolbar.Controls.Add(showLayer);
        layout.Controls.Add(toolbar, 0, 0);
        layout.Controls.Add(image, 0, 1);
        layout.Controls.Add(maskDetails, 0, 2);
    }

    private static Label LabelFor(string text)
    {
        return new Label { Text = text, AutoSize = true, Margin = new Padding(3, 5, 3, 5) };
    }

    private Label Heading(string text)
    {
        return new Label { Text = text, AutoSize = true, Font = new Font(Font.FontFamily, 13, FontStyle.Bold), Margin = new Padding(3, 11, 3, 4) };
    }

    private static Button ButtonFor(string text)
    {
        return new Button { Text = text, AutoSize = true, Padding = new Padding(8, 2, 8, 2) };
    }

    private static NumericUpDown Number(decimal min, decimal max, decimal value, int decimals)
    {
        return new NumericUpDown {
            Minimum = min, Maximum = max, Value = value, DecimalPlaces = decimals,
            Increment = decimals == 2 ? 0.01m : decimals == 1 ? 0.1m : 1m, Width = 90
        };
    }

    private static void FullRow(TableLayoutPanel layout, Control control)
    {
        layout.Controls.Add(control, 0, layout.RowCount++);
        layout.SetColumnSpan(control, 2);
    }

    private void Field(string text, NumericUpDown number)
    {
        int row = settings.RowCount++;
        settings.Controls.Add(LabelFor(text), 0, row);
        number.AccessibleName = text;
        settings.Controls.Add(number, 1, row);
    }

    private void SetStatus(string message) { status.Text = message; }

    private void SetBusy(bool value)
    {
        busy = value;
        settings.Enabled = !value;
        masks.Enabled = !value;
        progress.Visible = value;
        cancel.Visible = value;
        cancel.Enabled = value;
        showFile.Visible = outputFile != null;
        showLayer.Enabled = selectedLayer.Enabled = layerTable != null;
        slice.Enabled = modelPath.Text.Length != 0 && File.Exists(Engine);
    }

    private void ChooseModel()
    {
        using (var dialog = new OpenFileDialog { Filter = "Модели STL (*.stl)|*.stl", Title = "Открыть модель" })
        {
            if (dialog.ShowDialog(this) == DialogResult.OK)
                SelectModel(dialog.FileName);
        }
    }

    private void SelectModel(string path)
    {
        if (!String.Equals(Path.GetExtension(path), ".stl", StringComparison.OrdinalIgnoreCase) || !File.Exists(path))
        {
            SetStatus("Выберите существующую модель в формате STL.");
            return;
        }
        tabs.SelectedTab = prepare;
        modelPath.Text = Path.GetFullPath(path);
        modelPath.SelectionStart = 0;
        outputFile = null;
        SetBusy(false);
        SetStatus(File.Exists(Engine) ? "Модель выбрана. Проверьте принтер и параметры печати." : "Рядом с приложением не найден liquid-slicer-engine.exe.");
    }

    private string ChooseOutput(Printer p)
    {
        string suffix = "." + p.format;
        using (var dialog = new SaveFileDialog {
            Filter = "Задание принтера (*" + suffix + ")|*" + suffix,
            FileName = Path.GetFileNameWithoutExtension(modelPath.Text) + suffix,
            AddExtension = false, OverwritePrompt = false, Title = "Сохранить задание принтера"
        })
        {
            while (dialog.ShowDialog(this) == DialogResult.OK)
            {
                string path = dialog.FileName;
                if (!path.EndsWith(suffix, StringComparison.OrdinalIgnoreCase)
                    || (p.format == "ctb" && path.EndsWith(".gktwo.ctb", StringComparison.OrdinalIgnoreCase)))
                {
                    MessageBox.Show(this, "Введите имя с расширением " + suffix + ".", Text);
                }
                else if (File.Exists(path))
                {
                    MessageBox.Show(this, "Файл уже существует. Выберите другое имя.", Text);
                }
                else return path;
            }
        }
        return null;
    }

    private async void Slice()
    {
        if (busy) return;
        var p = (Printer)printer.SelectedItem;
        string destination = ChooseOutput(p);
        if (destination == null) return;
        string stage = Path.Combine(Path.GetDirectoryName(destination), ".liquid-" + Guid.NewGuid().ToString("N"));
        string stagedFile = Path.Combine(stage, "job." + p.format);
        var args = new List<string> {
            "slice", modelPath.Text, stagedFile, "--printer", p.Id,
            "--layer", layer.Value.ToString(Invariant), "--normal", normal.Value.ToString(Invariant),
            "--bottom", bottom.Value.ToString(Invariant), "--bottom-layers", bottomLayers.Value.ToString(Invariant)
        };
        if (supports.Checked) args.Add("--supports");
        await Operation("Нарезка модели…", async () =>
        {
            Directory.CreateDirectory(stage);
            try
            {
                await RunEngine(args);
                File.Move(stagedFile, destination);
            }
            finally
            {
                try { Directory.Delete(stage, true); }
                catch (IOException) { }
                catch (UnauthorizedAccessException) { }
            }
            outputFile = destination;
            SetStatus("Сохранено — " + Path.GetFileName(outputFile));
        });
        if (!busy && !IsDisposed && outputFile == destination)
            OpenMasks(destination, "Сохранено — " + Path.GetFileName(destination));
    }

    private static string CodecFor(string path)
    {
        string ext = Path.GetExtension(path).ToLowerInvariant();
        return ext == ".ctb" || ext == ".goo" || ext == ".fdg" ? ext.Substring(1) : null;
    }

    private void ChooseMasks()
    {
        using (var dialog = new OpenFileDialog { Filter = "Задания принтера (*.ctb;*.goo;*.fdg)|*.ctb;*.goo;*.fdg", Title = "Открыть готовое задание" })
        {
            if (dialog.ShowDialog(this) == DialogResult.OK) OpenMasks(dialog.FileName);
        }
    }

    private async void OpenMasks(string path, string completedStatus = null)
    {
        if (busy) return;
        string codec = CodecFor(path);
        if (codec == null || !File.Exists(path))
        {
            SetStatus("Выберите существующий файл CTB, GOO или FDG.");
            return;
        }
        tabs.SelectedTab = masks;
        ClearImage();
        layerTable = null;
        maskDetails.Text = Path.GetFileName(path);
        await Operation("Чтение слоёв…", async () =>
        {
            var data = await RunEngine(new[] { codec + "-info", Path.GetFullPath(path) });
            var layers = Json.Deserialize<decimal[][]>(Encoding.UTF8.GetString(data));
            if (layers == null || layers.Length == 0)
                throw new InvalidDataException("В задании нет слоёв.");
            maskFile = Path.GetFullPath(path);
            maskCodec = codec;
            layerTable = layers;
            selectedLayer.Maximum = layers.Length;
            selectedLayer.Value = 1;
            await DisplayLayer(0);
            SetStatus(completedStatus ?? "Задание открыто — " + Path.GetFileName(path));
        });
    }

    private async void ShowSelectedLayer()
    {
        if (busy || layerTable == null) return;
        await Operation("Чтение маски слоя…", async () =>
        {
            await DisplayLayer((int)selectedLayer.Value - 1);
            SetStatus("Задание — " + Path.GetFileName(maskFile));
        });
    }

    private async Task DisplayLayer(int index)
    {
        var bytes = await RunEngine(new[] { maskCodec + "-layer", maskFile, index.ToString(Invariant) });
        using (var stream = new MemoryStream(bytes))
        using (var source = Image.FromStream(stream))
        {
            // Keep a screen-sized copy so full resolution at 16K does not live in the UI.
            double scale = Math.Min(1, 1800.0 / Math.Max(source.Width, source.Height));
            var bitmap = new Bitmap(source, Math.Max(1, (int)(source.Width * scale)), Math.Max(1, (int)(source.Height * scale)));
            ClearImage();
            image.Image = bitmap;
        }
        var values = layerTable[index];
        maskDetails.Text = String.Format("Слой {0} из {1}  ·  Z {2:0.###} мм  ·  {3:0.##} с",
            index + 1, layerTable.Length, values[0], values[1]);
    }

    private void ClearImage()
    {
        var previous = image.Image;
        image.Image = null;
        if (previous != null) previous.Dispose();
    }

    private async Task Operation(string message, Func<Task> work)
    {
        cancelled = false;
        SetBusy(true);
        SetStatus(message);
        try { await work(); }
        catch (OperationCanceledException) { SetStatus("Операция отменена."); }
        catch (Exception error) { SetStatus(error.Message); }
        finally
        {
            SetBusy(false);
            if (closeWhenDone) Close();
        }
    }

    private async Task<byte[]> RunEngine(IEnumerable<string> arguments)
    {
        if (cancelled) throw new OperationCanceledException();
        if (!File.Exists(Engine))
            throw new FileNotFoundException("Рядом с приложением не найден liquid-slicer-engine.exe.");
        using (var process = new Process())
        using (var output = new MemoryStream())
        {
            process.StartInfo = new ProcessStartInfo {
                FileName = Engine, Arguments = String.Join(" ", arguments.Select(Quote)),
                UseShellExecute = false, CreateNoWindow = true,
                RedirectStandardOutput = true, RedirectStandardError = true,
                StandardErrorEncoding = Encoding.UTF8
            };
            process.Start();
            active = process;
            try
            {
                var stdout = process.StandardOutput.BaseStream.CopyToAsync(output);
                var stderr = process.StandardError.ReadToEndAsync();
                await Task.WhenAll(stdout, stderr, Task.Run((Action)process.WaitForExit));
                if (cancelled) throw new OperationCanceledException();
                if (process.ExitCode != 0)
                {
                    string error = stderr.Result.Trim();
                    throw new InvalidOperationException(error.Length == 0 ? "Ошибка движка (" + process.ExitCode + ")." : error);
                }
                return output.ToArray();
            }
            finally { active = null; }
        }
    }

    private void CancelOperation()
    {
        cancelled = true;
        cancel.Enabled = false;
        if (active == null) return;
        try { active.Kill(); }
        catch (InvalidOperationException) { }
        catch (System.ComponentModel.Win32Exception error) { SetStatus(error.Message); }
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
