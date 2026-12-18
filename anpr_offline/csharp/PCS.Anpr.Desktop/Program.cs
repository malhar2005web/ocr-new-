using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Runtime.Serialization;
using System.Runtime.Serialization.Json;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;
using PCS.Anpr;

namespace PCS.Anpr.Desktop
{
    static class Program
    {
        [STAThread]
        static void Main()
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new MainForm());
        }
    }

    sealed class MainForm : Form
    {
        private readonly Color _bgApp = Color.FromArgb(237, 247, 245);
        private readonly Color _bgCard = Color.White;
        private readonly Color _primary = Color.FromArgb(15, 118, 110);
        private readonly Color _border = Color.FromArgb(205, 228, 223);
        private readonly Color _textMain = Color.FromArgb(15, 41, 38);
        private readonly Color _textMuted = Color.FromArgb(82, 113, 108);

        private AnprClient _client;
        private AnprResult _current;
        private string _currentOriginalPath = "";

        private Label _lblStatus;
        private Label _lblAiStatus;
        private System.Windows.Forms.Timer _aiPollTimer;
        private Button _btnUpload;
        private Button _btnReview;
        private Button _btnCopyJson;
        private Button _btnRefresh;

        private PictureBox _picOriginal;
        private PictureBox _picCrop;
        private Label _lblPlateBig;
        private Label _lblBadge;
        private Label _lblMeta;
        private TextBox _txtJson;
        private DataGridView _gridHistory;

        public MainForm()
        {
            Text = "PCS Vehicle ANPR — Offline Desktop App";
            Width = 1220;
            Height = 780;
            MinimumSize = new Size(980, 640);
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = _bgApp;
            AllowDrop = true;

            BuildUi();

            DragEnter += OnDragEnterImage;
            DragDrop += OnDragDropImage;
            Shown += async (_, __) => await InitializeEngineAsync();
            FormClosing += (_, __) =>
            {
                try { _aiPollTimer?.Stop(); _aiPollTimer?.Dispose(); } catch { }
                try { _client?.Dispose(); } catch { }
            };
        }

        private void BuildUi()
        {
            var header = new Panel
            {
                Dock = DockStyle.Top,
                Height = 68,
                BackColor = _bgCard,
                Padding = new Padding(18, 12, 18, 12)
            };
            header.Paint += (s, e) => e.Graphics.DrawLine(new Pen(_border), 0, header.Height - 1, header.Width, header.Height - 1);

            var title = new Label
            {
                Text = "PCS Vehicle ANPR",
                Font = new Font("Segoe UI", 14F, FontStyle.Bold),
                ForeColor = _textMain,
                AutoSize = true,
                Location = new Point(18, 10)
            };
            var sub = new Label
            {
                Text = "100% Offline ONNX + RapidOCR + Local SQLite",
                Font = new Font("Segoe UI", 9F),
                ForeColor = _textMuted,
                AutoSize = true,
                Location = new Point(20, 38)
            };

            _lblStatus = new Label
            {
                Text = "Starting offline engine...",
                Font = new Font("Segoe UI", 9F, FontStyle.Bold),
                ForeColor = Color.FromArgb(180, 83, 9),
                BackColor = Color.FromArgb(254, 243, 199),
                AutoSize = true,
                Padding = new Padding(10, 5, 10, 5),
                Location = new Point(275, 10)
            };

            _lblAiStatus = new Label
            {
                Text = "Local AI: Checking...",
                Font = new Font("Segoe UI", 8.5F, FontStyle.Bold),
                ForeColor = _textMuted,
                BackColor = Color.FromArgb(243, 250, 248),
                AutoSize = true,
                Padding = new Padding(8, 4, 8, 4),
                Location = new Point(275, 38),
                Cursor = Cursors.Hand
            };
            _lblAiStatus.Click += async (_, __) =>
            {
                if (_client == null) return;
                try
                {
                    await Task.Run(() => _client.SetupLocalAiJson(force: true, background: true));
                    _aiPollTimer?.Start();
                    await RefreshAiStatusAsync();
                }
                catch { }
            };

            _btnUpload = MakeButton("Upload Vehicle Image", _primary, Color.White, 170);
            _btnUpload.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            _btnUpload.Enabled = false;
            _btnUpload.Click += (_, __) => PickAndDetect();

            _btnReview = MakeButton("Verify / Edit Plate", Color.White, _textMain, 138);
            _btnReview.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            _btnReview.Enabled = false;
            _btnReview.Click += (_, __) => OpenReviewDialog();

            _btnCopyJson = MakeButton("Copy JSON", Color.White, _textMain, 102);
            _btnCopyJson.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            _btnCopyJson.Enabled = false;
            _btnCopyJson.Click += (_, __) =>
            {
                if (_current != null && !string.IsNullOrEmpty(_current.RawJson))
                {
                    Clipboard.SetText(_current.RawJson);
                    MessageBox.Show("JSON copied to clipboard.", "PCS ANPR", MessageBoxButtons.OK, MessageBoxIcon.Information);
                }
            };

            _btnRefresh = MakeButton("Refresh", Color.White, _textMain, 84);
            _btnRefresh.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            _btnRefresh.Enabled = false;
            _btnRefresh.Click += async (_, __) => await LoadHistoryAsync();

            _btnUpload.Location = new Point(header.Width - 190, 16);
            _btnReview.Location = new Point(header.Width - 336, 16);
            _btnCopyJson.Location = new Point(header.Width - 446, 16);
            _btnRefresh.Location = new Point(header.Width - 538, 16);

            header.Controls.AddRange(new Control[] { title, sub, _lblStatus, _lblAiStatus, _btnRefresh, _btnCopyJson, _btnReview, _btnUpload });
            Controls.Add(header);

            var mainSplit = new SplitContainer
            {
                Dock = DockStyle.Fill,
                SplitterDistance = 560,
                BackColor = _bgApp,
                Padding = new Padding(14)
            };
            Controls.Add(mainSplit);
            mainSplit.BringToFront();

            // Left split: Original photo + Recent SQLite History
            var leftSplit = new SplitContainer
            {
                Dock = DockStyle.Fill,
                Orientation = Orientation.Horizontal,
                SplitterDistance = 390,
                BackColor = _bgApp
            };
            mainSplit.Panel1.Controls.Add(leftSplit);

            var origCard = MakeCard("Original Vehicle Photo (or Drag & Drop Image Here)");
            _picOriginal = new PictureBox
            {
                Dock = DockStyle.Fill,
                SizeMode = PictureBoxSizeMode.Zoom,
                BackColor = Color.FromArgb(243, 250, 248)
            };
            origCard.Controls.Add(_picOriginal);
            _picOriginal.BringToFront();
            leftSplit.Panel1.Controls.Add(origCard);

            var histCard = MakeCard("Recent Scans (Local SQLite)");
            _gridHistory = new DataGridView
            {
                Dock = DockStyle.Fill,
                ReadOnly = true,
                AllowUserToAddRows = false,
                AllowUserToDeleteRows = false,
                SelectionMode = DataGridViewSelectionMode.FullRowSelect,
                MultiSelect = false,
                AutoSizeColumnsMode = DataGridViewAutoSizeColumnsMode.Fill,
                BackgroundColor = Color.White,
                BorderStyle = BorderStyle.None,
                RowHeadersVisible = false
            };
            _gridHistory.Columns.Add("sr", "SR NO");
            _gridHistory.Columns.Add("plate", "Plate Number");
            _gridHistory.Columns.Add("status", "Status");
            _gridHistory.Columns.Add("conf", "Confidence");
            _gridHistory.Columns.Add("file", "File");
            _gridHistory.Columns["sr"].FillWeight = 14;
            _gridHistory.Columns["plate"].FillWeight = 26;
            _gridHistory.Columns["status"].FillWeight = 22;
            _gridHistory.Columns["conf"].FillWeight = 16;
            _gridHistory.Columns["file"].FillWeight = 22;
            _gridHistory.CellDoubleClick += async (_, e) =>
            {
                if (e.RowIndex >= 0 && int.TryParse(Convert.ToString(_gridHistory.Rows[e.RowIndex].Cells["sr"].Value), out int sr))
                    await LoadBySrNoAsync(sr);
            };
            histCard.Controls.Add(_gridHistory);
            _gridHistory.BringToFront();
            leftSplit.Panel2.Controls.Add(histCard);

            // Right panel: Plate hero + Cropped image + Details + JSON
            var rightCard = MakeCard("Detection Result");
            mainSplit.Panel2.Controls.Add(rightCard);

            var rightLayout = new TableLayoutPanel
            {
                Dock = DockStyle.Fill,
                RowCount = 4,
                ColumnCount = 1,
                BackColor = Color.White
            };
            rightLayout.RowStyles.Add(new RowStyle(SizeType.Absolute, 88));
            rightLayout.RowStyles.Add(new RowStyle(SizeType.Absolute, 118));
            rightLayout.RowStyles.Add(new RowStyle(SizeType.Absolute, 96));
            rightLayout.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            rightCard.Controls.Add(rightLayout);
            rightLayout.BringToFront();

            var heroPanel = new Panel
            {
                Dock = DockStyle.Fill,
                BackColor = Color.FromArgb(223, 244, 240),
                Padding = new Padding(14, 10, 14, 10)
            };
            _lblPlateBig = new Label
            {
                Text = "Upload a Vehicle Photo",
                Font = new Font("Consolas", 21F, FontStyle.Bold),
                ForeColor = _textMain,
                AutoSize = true,
                Location = new Point(12, 22)
            };
            _lblBadge = new Label
            {
                Text = "READY",
                Font = new Font("Segoe UI", 8.5F, FontStyle.Bold),
                ForeColor = _primary,
                BackColor = Color.White,
                AutoSize = true,
                Padding = new Padding(8, 4, 8, 4),
                Anchor = AnchorStyles.Top | AnchorStyles.Right,
                Location = new Point(heroPanel.Width - 135, 28)
            };
            heroPanel.Controls.AddRange(new Control[] { _lblPlateBig, _lblBadge });
            rightLayout.Controls.Add(heroPanel, 0, 0);

            var cropPanel = new Panel
            {
                Dock = DockStyle.Fill,
                Padding = new Padding(0, 8, 0, 4),
                BackColor = Color.White
            };
            var cropTitle = new Label
            {
                Text = "Cropped & Enhanced Plate (OCR Input)",
                Dock = DockStyle.Top,
                Height = 20,
                Font = new Font("Segoe UI", 8.5F, FontStyle.Bold),
                ForeColor = _textMuted
            };
            _picCrop = new PictureBox
            {
                Dock = DockStyle.Fill,
                SizeMode = PictureBoxSizeMode.Zoom,
                BackColor = Color.FromArgb(24, 28, 30)
            };
            cropPanel.Controls.Add(_picCrop);
            cropPanel.Controls.Add(cropTitle);
            rightLayout.Controls.Add(cropPanel, 0, 1);

            _lblMeta = new Label
            {
                Dock = DockStyle.Fill,
                Font = new Font("Segoe UI", 9.5F),
                ForeColor = _textMain,
                BackColor = Color.FromArgb(243, 250, 248),
                Padding = new Padding(12, 10, 12, 10),
                Text = "Select or drop an image to detect vehicle number plate offline."
            };
            rightLayout.Controls.Add(_lblMeta, 0, 2);

            _txtJson = new TextBox
            {
                Dock = DockStyle.Fill,
                Multiline = true,
                ReadOnly = true,
                ScrollBars = ScrollBars.Both,
                WordWrap = false,
                Font = new Font("Consolas", 9F),
                BackColor = Color.FromArgb(15, 32, 39),
                ForeColor = Color.FromArgb(216, 243, 236),
                BorderStyle = BorderStyle.FixedSingle
            };
            rightLayout.Controls.Add(_txtJson, 0, 3);
        }

        private Panel MakeCard(string title)
        {
            var p = new Panel { Dock = DockStyle.Fill, BackColor = _bgCard, Padding = new Padding(12), Margin = new Padding(6) };
            var lbl = new Label
            {
                Text = title,
                Dock = DockStyle.Top,
                Height = 26,
                Font = new Font("Segoe UI", 9.5F, FontStyle.Bold),
                ForeColor = _textMain
            };
            p.Controls.Add(lbl);
            return p;
        }

        private Button MakeButton(string text, Color bg, Color fg, int width)
        {
            return new Button
            {
                Text = text,
                Width = width,
                Height = 36,
                FlatStyle = FlatStyle.Flat,
                BackColor = bg,
                ForeColor = fg,
                Font = new Font("Segoe UI", 9F, FontStyle.Bold),
                Cursor = Cursors.Hand
            };
        }

        private async Task InitializeEngineAsync()
        {
            try
            {
                var exePath = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "PCS_ANPR.exe");
                await Task.Run(() =>
                {
                    _client = new AnprClient(exePath);
                    if (!_client.IsHealthy())
                        throw new Exception("Offline engine failed health check.");
                });

                SetStatus("Engine Ready (Offline ONNX)", Color.FromArgb(5, 150, 105), Color.FromArgb(209, 250, 229));
                _btnUpload.Enabled = true;
                _btnRefresh.Enabled = true;
                StartAiStatusPolling();
                await LoadHistoryAsync();
            }
            catch (Exception ex)
            {
                SetStatus("Engine Error", Color.FromArgb(185, 28, 28), Color.FromArgb(254, 226, 226));
                MessageBox.Show("Failed to start PCS_ANPR.exe:\n" + ex.Message, "PCS ANPR Error", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        }

        private void SetStatus(string text, Color fg, Color bg)
        {
            _lblStatus.Text = text;
            _lblStatus.ForeColor = fg;
            _lblStatus.BackColor = bg;
        }

        private void StartAiStatusPolling()
        {
            _aiPollTimer = new System.Windows.Forms.Timer { Interval = 3000 };
            _aiPollTimer.Tick += async (_, __) => await RefreshAiStatusAsync();
            _aiPollTimer.Start();
            _ = RefreshAiStatusAsync();
        }

        private async Task RefreshAiStatusAsync()
        {
            if (_client == null) return;
            try
            {
                var json = await Task.Run(() => _client.GetLocalAiStatusJson());
                var st = Deserialize<AiStatusWire>(json);
                if (st == null) return;

                if (st.ModelReady)
                {
                    _lblAiStatus.Text = $"Local AI Ready ({st.ModelName})";
                    _lblAiStatus.ForeColor = Color.FromArgb(5, 150, 105);
                    _lblAiStatus.BackColor = Color.FromArgb(209, 250, 229);
                    _aiPollTimer?.Stop();
                }
                else if (st.State == "checking" || st.State == "installing_ollama" || st.State == "pulling_model")
                {
                    _lblAiStatus.Text = st.Message ?? "Setting up Local AI...";
                    _lblAiStatus.ForeColor = Color.FromArgb(180, 83, 9);
                    _lblAiStatus.BackColor = Color.FromArgb(254, 243, 199);
                }
                else
                {
                    _lblAiStatus.Text = (st.Message ?? "Fast OCR Only") + " (Click to Setup AI)";
                    _lblAiStatus.ForeColor = _textMuted;
                    _lblAiStatus.BackColor = Color.FromArgb(243, 250, 248);
                    _aiPollTimer?.Stop();
                }
            }
            catch { }
        }

        private void OnDragEnterImage(object sender, DragEventArgs e)
        {
            if (e.Data != null && e.Data.GetDataPresent(DataFormats.FileDrop))
                e.Effect = DragDropEffects.Copy;
        }

        private async void OnDragDropImage(object sender, DragEventArgs e)
        {
            var files = e.Data?.GetData(DataFormats.FileDrop) as string[];
            if (files != null && files.Length > 0 && _client != null)
                await RunDetectionAsync(files[0]);
        }

        private async void PickAndDetect()
        {
            using (var dlg = new OpenFileDialog())
            {
                dlg.Filter = "Vehicle Images|*.jpg;*.jpeg;*.png;*.bmp;*.webp;*.tif;*.tiff";
                dlg.Title = "Select Vehicle Photo";
                if (dlg.ShowDialog() == DialogResult.OK)
                    await RunDetectionAsync(dlg.FileName);
            }
        }

        private async Task RunDetectionAsync(string imagePath)
        {
            if (_client == null || string.IsNullOrWhiteSpace(imagePath) || !File.Exists(imagePath)) return;

            _btnUpload.Enabled = false;
            SetStatus("Detecting Plate...", Color.FromArgb(180, 83, 9), Color.FromArgb(254, 243, 199));
            _currentOriginalPath = imagePath;

            try
            {
                LoadOriginalPicture(imagePath);
                var res = await Task.Run(() => _client.DetectPlate(imagePath, saveCrops: true, includeCropBase64: true));
                DisplayResult(res);
                await LoadHistoryAsync();
                SetStatus("Engine Ready (Offline ONNX)", Color.FromArgb(5, 150, 105), Color.FromArgb(209, 250, 229));
            }
            catch (Exception ex)
            {
                SetStatus("Detection Failed", Color.FromArgb(185, 28, 28), Color.FromArgb(254, 226, 226));
                MessageBox.Show(ex.Message, "Detection Error", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
            finally
            {
                _btnUpload.Enabled = true;
            }
        }

        private async Task LoadBySrNoAsync(int srNo)
        {
            if (_client == null) return;
            try
            {
                var res = await Task.Run(() => _client.GetBySrNo(srNo, includeCropBase64: true));
                var origCandidate = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "anpr_data", "storage", "originals");
                if (Directory.Exists(origCandidate) && !string.IsNullOrEmpty(res.Filename))
                {
                    var matches = Directory.GetFiles(origCandidate, "*_" + res.Filename);
                    if (matches.Length > 0)
                        LoadOriginalPicture(matches[0]);
                }
                DisplayResult(res);
            }
            catch (Exception ex)
            {
                MessageBox.Show(ex.Message, "Load Error", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        }

        private void LoadOriginalPicture(string path)
        {
            try
            {
                byte[] bytes = File.ReadAllBytes(path);
                using (var ms = new MemoryStream(bytes))
                using (var tmp = Image.FromStream(ms))
                {
                    _picOriginal.Image?.Dispose();
                    _picOriginal.Image = new Bitmap(tmp);
                }
            }
            catch { }
        }

        private void DisplayResult(AnprResult res)
        {
            _current = res;
            _btnReview.Enabled = res != null && res.SrNo > 0;
            _btnCopyJson.Enabled = res != null && !string.IsNullOrEmpty(res.RawJson);

            if (res == null) return;

            _lblPlateBig.Text = !string.IsNullOrEmpty(res.FormattedPlate)
                ? res.FormattedPlate
                : (!string.IsNullOrEmpty(res.PlateNumber) ? res.PlateNumber : "NO PLATE DETECTED");

            bool isOk = res.VerificationStatus == "format_valid" || res.VerificationStatus == "manually_verified";
            _lblBadge.Text = res.VerificationStatus == "manually_verified"
                ? "MANUALLY VERIFIED"
                : (res.VerificationStatus == "format_valid" ? "FORMAT VALID" : "NEEDS REVIEW");
            _lblBadge.ForeColor = isOk ? Color.FromArgb(5, 150, 105) : Color.FromArgb(180, 83, 9);
            _lblBadge.BackColor = isOk ? Color.FromArgb(209, 250, 229) : Color.FromArgb(254, 243, 199);

            _lblMeta.Text =
                $"SR NO: #{res.SrNo}   |   File: {res.Filename}   |   Time: {res.ProcessingMs} ms\r\n" +
                $"Confidence: {(res.Confidence * 100):F1}% (OBB: {(res.DetectionConfidence * 100):F1}%, OCR: {(res.OcrConfidence * 100):F1}%)\r\n" +
                $"Raw OCR: {res.RawText}  ->  Corrected: {res.CorrectedText}   |   Engine: {res.Engine} ({res.PlateLayout})\r\n" +
                $"RTO Breakdown: State={res.StateCode} | RTO={res.RtoCode} | Series={res.Series} | No={res.Number}";

            if (!string.IsNullOrEmpty(res.CroppedImageBase64))
            {
                try
                {
                    byte[] cropBytes = Convert.FromBase64String(res.CroppedImageBase64);
                    using (var ms = new MemoryStream(cropBytes))
                    using (var tmp = Image.FromStream(ms))
                    {
                        _picCrop.Image?.Dispose();
                        _picCrop.Image = new Bitmap(tmp);
                    }
                }
                catch { _picCrop.Image = null; }
            }
            else
            {
                _picCrop.Image = null;
            }

            _txtJson.Text = PrettyJson(res.RawJson);
        }

        private async Task LoadHistoryAsync()
        {
            if (_client == null) return;
            try
            {
                var json = await Task.Run(() => _client.ListRecentJson(page: 1, limit: 30));
                var listDto = Deserialize<ListWire>(json);
                _gridHistory.Rows.Clear();
                if (listDto?.Records == null) return;

                foreach (var r in listDto.Records)
                {
                    string plate = r.Data?.FormattedPlate ?? r.Data?.PlateNumber ?? "—";
                    string st = r.Data?.VerificationStatus ?? r.Status ?? "";
                    string conf = r.Data != null ? $"{(r.Data.Confidence * 100):F0}%" : "—";
                    _gridHistory.Rows.Add(r.SrNo, plate, st, conf, r.Filename ?? "");
                }
            }
            catch { }
        }

        private async void OpenReviewDialog()
        {
            if (_current == null || _client == null) return;
            using (var dlg = new Form())
            {
                dlg.Text = $"Manual Review & Verify (SR #{_current.SrNo})";
                dlg.Width = 420;
                dlg.Height = 230;
                dlg.FormBorderStyle = FormBorderStyle.FixedDialog;
                dlg.MaximizeBox = false;
                dlg.MinimizeBox = false;
                dlg.StartPosition = FormStartPosition.CenterParent;

                var lbl = new Label { Text = "Enter Correct Plate Number:", Left = 20, Top = 22, Width = 360, Font = new Font("Segoe UI", 9.5F, FontStyle.Bold) };
                var txt = new TextBox
                {
                    Text = _current.PlateNumber,
                    Left = 20,
                    Top = 52,
                    Width = 360,
                    Font = new Font("Consolas", 14F, FontStyle.Bold),
                    CharacterCasing = CharacterCasing.Upper
                };
                var btnSave = MakeButton("Save & Verify", _primary, Color.White, 130);
                btnSave.Left = 250;
                btnSave.Top = 115;
                btnSave.DialogResult = DialogResult.OK;

                var btnCancel = MakeButton("Cancel", Color.White, _textMain, 95);
                btnCancel.Left = 145;
                btnCancel.Top = 115;
                btnCancel.DialogResult = DialogResult.Cancel;

                dlg.Controls.AddRange(new Control[] { lbl, txt, btnCancel, btnSave });
                dlg.AcceptButton = btnSave;

                if (dlg.ShowDialog(this) == DialogResult.OK && !string.IsNullOrWhiteSpace(txt.Text))
                {
                    try
                    {
                        string typed = txt.Text.Trim().ToUpperInvariant();
                        int sr = _current.SrNo;
                        var updated = await Task.Run(() => _client.SubmitReview(sr, typed));
                        DisplayResult(updated);
                        await LoadHistoryAsync();
                    }
                    catch (Exception ex)
                    {
                        MessageBox.Show(ex.Message, "Review Error", MessageBoxButtons.OK, MessageBoxIcon.Error);
                    }
                }
            }
        }

        private static string PrettyJson(string raw)
        {
            if (string.IsNullOrWhiteSpace(raw)) return "{}";
            var sb = new StringBuilder();
            int indent = 0;
            bool inQuotes = false;
            bool esc = false;
            foreach (char ch in raw)
            {
                if (esc) { sb.Append(ch); esc = false; continue; }
                if (ch == '\\' && inQuotes) { sb.Append(ch); esc = true; continue; }
                if (ch == '"') { inQuotes = !inQuotes; sb.Append(ch); continue; }
                if (!inQuotes)
                {
                    if (ch == '{' || ch == '[') { sb.Append(ch).AppendLine().Append(new string(' ', ++indent * 2)); continue; }
                    if (ch == '}' || ch == ']') { sb.AppendLine().Append(new string(' ', Math.Max(0, --indent) * 2)).Append(ch); continue; }
                    if (ch == ',') { sb.Append(ch).AppendLine().Append(new string(' ', indent * 2)); continue; }
                    if (ch == ':') { sb.Append(": "); continue; }
                    if (char.IsWhiteSpace(ch)) continue;
                }
                sb.Append(ch);
            }
            return sb.ToString();
        }

        private static T Deserialize<T>(string json) where T : class
        {
            if (string.IsNullOrWhiteSpace(json)) return null;
            var ser = new DataContractJsonSerializer(typeof(T));
            using (var ms = new MemoryStream(Encoding.UTF8.GetBytes(json)))
            {
                return ser.ReadObject(ms) as T;
            }
        }

        [DataContract]
        private sealed class ListWire
        {
            [DataMember(Name = "records")] public List<RecordWire> Records { get; set; }
        }

        [DataContract]
        private sealed class RecordWire
        {
            [DataMember(Name = "sr_no")] public int SrNo { get; set; }
            [DataMember(Name = "filename")] public string Filename { get; set; }
            [DataMember(Name = "status")] public string Status { get; set; }
            [DataMember(Name = "data")] public DataWire Data { get; set; }
        }

        [DataContract]
        private sealed class DataWire
        {
            [DataMember(Name = "plate_number")] public string PlateNumber { get; set; }
            [DataMember(Name = "formatted_plate")] public string FormattedPlate { get; set; }
            [DataMember(Name = "confidence")] public double Confidence { get; set; }
            [DataMember(Name = "verification_status")] public string VerificationStatus { get; set; }
        }

        [DataContract]
        private sealed class AiStatusWire
        {
            [DataMember(Name = "state")] public string State { get; set; }
            [DataMember(Name = "message")] public string Message { get; set; }
            [DataMember(Name = "model_ready")] public bool ModelReady { get; set; }
            [DataMember(Name = "model_name")] public string ModelName { get; set; }
        }
    }
}
