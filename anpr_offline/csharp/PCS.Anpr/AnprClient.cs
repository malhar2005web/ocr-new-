using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.Serialization;
using System.Runtime.Serialization.Json;
using System.Text;

namespace PCS.Anpr
{
    /// <summary>
    /// Parsed offline ANPR detection result returned by <see cref="AnprClient"/>.
    /// </summary>
    public sealed class AnprResult
    {
        public bool Success { get; set; }
        public int SrNo { get; set; }
        public string Filename { get; set; } = "";
        public string Status { get; set; } = "";
        public int TotalPlates { get; set; }
        public int ProcessingMs { get; set; }
        public string PlateNumber { get; set; } = "";
        public string FormattedPlate { get; set; } = "";
        public string StateCode { get; set; } = "";
        public string RtoCode { get; set; } = "";
        public string Series { get; set; } = "";
        public string Number { get; set; } = "";
        public string PlateLayout { get; set; } = "";
        public double Confidence { get; set; }
        public double DetectionConfidence { get; set; }
        public double OcrConfidence { get; set; }
        public string VerificationStatus { get; set; } = "";
        public bool NeedsReview { get; set; }
        public string RawText { get; set; } = "";
        public string CorrectedText { get; set; } = "";
        public string Engine { get; set; } = "";
        public string CroppedImageBase64 { get; set; } = "";
        public string Error { get; set; } = "";
        public string RawJson { get; set; } = "";
    }

    /// <summary>
    /// AnyCPU .NET wrapper around standalone offline PCS_ANPR.exe.
    /// Works in 32-bit (x86), 64-bit (x64), and AnyCPU C# apps (.NET Framework 4.6.1+ and .NET 6/8/10).
    /// Launches PCS_ANPR.exe silently in persistent worker mode with zero CMD popup, zero browser, and zero HTTP ports.
    /// </summary>
    public sealed class AnprClient : IDisposable
    {
        private readonly string _exePath;
        private readonly string _dbPath;
        private readonly bool _autoSetupLocalAi;
        private readonly object _sync = new object();
        private Process _worker;
        private StreamWriter _workerStdin;
        private int _requestSeq;
        private bool _disposed;

        /// <summary>
        /// Initializes client assuming PCS_ANPR.exe is in the same folder as PCS.Anpr.dll or app base directory.
        /// </summary>
        public AnprClient() : this(ResolveDefaultExePath(), null, true)
        {
        }

        /// <summary>
        /// Initializes client with explicit path to PCS_ANPR.exe and optional custom SQLite DB path.
        /// </summary>
        public AnprClient(string exePath, string dbPath = null) : this(exePath, dbPath, true)
        {
        }

        /// <summary>
        /// Initializes client with explicit path to PCS_ANPR.exe, custom SQLite DB path,
        /// and optional non-blocking background Ollama/Qwen3-VL-2B auto-setup toggle.
        /// </summary>
        public AnprClient(string exePath, string dbPath, bool autoSetupLocalAi)
        {
            if (string.IsNullOrWhiteSpace(exePath))
                throw new ArgumentException("exePath cannot be empty.", nameof(exePath));

            _exePath = Path.GetFullPath(exePath);
            if (!File.Exists(_exePath))
                throw new FileNotFoundException($"PCS_ANPR.exe not found at: {_exePath}", _exePath);

            _dbPath = string.IsNullOrWhiteSpace(dbPath) ? null : Path.GetFullPath(dbPath);
            _autoSetupLocalAi = autoSetupLocalAi;
        }

        private static string ResolveDefaultExePath()
        {
            var asmDir = Path.GetDirectoryName(typeof(AnprClient).Assembly.Location) ?? AppDomain.CurrentDomain.BaseDirectory;
            var candidate1 = Path.Combine(asmDir, "PCS_ANPR.exe");
            if (File.Exists(candidate1)) return candidate1;
            var candidate2 = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "PCS_ANPR.exe");
            return candidate2;
        }

        /// <summary>
        /// Checks whether local Ollama + Qwen3-VL-2B AI fallback is ready, downloading, or skipped.
        /// </summary>
        public string GetLocalAiStatusJson()
        {
            return SendWorkerRequest(new WorkerRequest { Action = "llm_status" });
        }

        /// <summary>
        /// Triggers local Ollama + Qwen3-VL-2B check/install (non-blocking by default).
        /// </summary>
        public string SetupLocalAiJson(bool force = false, bool background = true)
        {
            return SendWorkerRequest(new WorkerRequest
            {
                Action = "setup_llm",
                Force = force,
                Background = background
            });
        }

        /// <summary>
        /// Checks that the offline ONNX + RapidOCR engine is loaded and healthy.
        /// </summary>
        public bool IsHealthy()
        {
            var json = SendWorkerRequest(new WorkerRequest { Action = "health" });
            var dto = Deserialize<WireResponse>(json);
            return dto != null && dto.Success && string.Equals(dto.Status, "ok", StringComparison.OrdinalIgnoreCase);
        }

        /// <summary>
        /// Detects vehicle number plate from an image file path and saves record to local SQLite.
        /// </summary>
        public AnprResult DetectPlate(string imagePath, bool saveCrops = true, bool includeCropBase64 = true)
        {
            var json = DetectPlateJson(imagePath, structuredOnly: false, saveCrops: saveCrops, includeCropBase64: includeCropBase64);
            return MapResult(json);
        }

        /// <summary>
        /// Detects vehicle number plate from in-memory image bytes and saves record to local SQLite.
        /// </summary>
        public AnprResult DetectPlateBytes(byte[] imageBytes, string filename = "vehicle.jpg", bool saveCrops = true, bool includeCropBase64 = true)
        {
            if (imageBytes == null || imageBytes.Length == 0)
                throw new ArgumentException("imageBytes cannot be empty.", nameof(imageBytes));

            var json = SendWorkerRequest(new WorkerRequest
            {
                Action = "detect_base64",
                ImageBase64 = Convert.ToBase64String(imageBytes),
                Filename = string.IsNullOrWhiteSpace(filename) ? "vehicle.jpg" : filename,
                Structured = false,
                WithCrop = includeCropBase64,
                SaveCrops = saveCrops
            });
            return MapResult(json);
        }

        /// <summary>
        /// Detects vehicle number plate from an image file path and returns the raw JSON string.
        /// </summary>
        public string DetectPlateJson(string imagePath, bool structuredOnly = false, bool saveCrops = true, bool includeCropBase64 = true)
        {
            if (string.IsNullOrWhiteSpace(imagePath))
                throw new ArgumentException("imagePath cannot be empty.", nameof(imagePath));

            return SendWorkerRequest(new WorkerRequest
            {
                Action = "detect_file",
                ImagePath = Path.GetFullPath(imagePath),
                Structured = structuredOnly,
                WithCrop = includeCropBase64,
                SaveCrops = saveCrops
            });
        }

        /// <summary>
        /// Retrieves a saved vehicle record from SQLite by SR NO.
        /// </summary>
        public AnprResult GetBySrNo(int srNo, bool includeCropBase64 = true)
        {
            var json = GetBySrNoJson(srNo, structuredOnly: false, includeCropBase64: includeCropBase64);
            return MapResult(json);
        }

        /// <summary>
        /// Retrieves raw JSON (full or structured-only) for a saved SR NO.
        /// </summary>
        public string GetBySrNoJson(int srNo, bool structuredOnly = false, bool includeCropBase64 = true)
        {
            return SendWorkerRequest(new WorkerRequest
            {
                Action = "get",
                SrNo = srNo,
                Structured = structuredOnly,
                WithCrop = includeCropBase64
            });
        }

        /// <summary>
        /// Searches saved SQLite scan history by registration plate number (latest first).
        /// </summary>
        public string SearchByPlateJson(string plateNumber, int limit = 25)
        {
            return SendWorkerRequest(new WorkerRequest
            {
                Action = "search",
                PlateNumber = plateNumber ?? "",
                Limit = limit
            });
        }

        /// <summary>
        /// Lists recent saved vehicle ANPR records from local SQLite (latest first).
        /// </summary>
        public string ListRecentJson(int page = 1, int limit = 25)
        {
            return SendWorkerRequest(new WorkerRequest
            {
                Action = "list",
                Page = page,
                Limit = limit
            });
        }

        /// <summary>
        /// Manually updates/verifies an extracted plate record in SQLite and returns the updated result.
        /// </summary>
        public AnprResult SubmitReview(
            int srNo,
            string plateNumber,
            string formattedPlate = null,
            string stateCode = null,
            string rtoCode = null,
            string series = null,
            string number = null,
            string plateLayout = "two_line",
            string verificationStatus = "manually_verified",
            bool includeCropBase64 = true)
        {
            var json = SubmitReviewJson(
                srNo, plateNumber, formattedPlate, stateCode, rtoCode, series, number,
                plateLayout, verificationStatus, includeCropBase64);
            return MapResult(json);
        }

        /// <summary>
        /// Manually updates/verifies an extracted plate record in SQLite and returns raw JSON.
        /// </summary>
        public string SubmitReviewJson(
            int srNo,
            string plateNumber,
            string formattedPlate = null,
            string stateCode = null,
            string rtoCode = null,
            string series = null,
            string number = null,
            string plateLayout = "two_line",
            string verificationStatus = "manually_verified",
            bool includeCropBase64 = true)
        {
            return SendWorkerRequest(new WorkerRequest
            {
                Action = "review",
                SrNo = srNo,
                PlateNumber = plateNumber ?? "",
                FormattedPlate = formattedPlate,
                StateCode = stateCode,
                RtoCode = rtoCode,
                Series = series,
                Number = number,
                PlateLayout = plateLayout,
                VerificationStatus = verificationStatus,
                WithCrop = includeCropBase64
            });
        }

        private string SendWorkerRequest(WorkerRequest req)
        {
            lock (_sync)
            {
                if (_disposed)
                    throw new ObjectDisposedException(nameof(AnprClient));

                EnsureWorkerRunning();
                req.Id = ++_requestSeq;

                var payload = Serialize(req);
                _workerStdin.WriteLine(payload);
                _workerStdin.Flush();

                var respLine = _worker.StandardOutput.ReadLine();
                if (respLine == null)
                {
                    var errText = TryReadStderr();
                    KillWorker();
                    throw new InvalidOperationException($"PCS_ANPR.exe worker terminated unexpectedly. {errText}".Trim());
                }
                return respLine;
            }
        }

        private void EnsureWorkerRunning()
        {
            if (_worker != null && !_worker.HasExited)
                return;

            KillWorker();

            var args = "--worker";
            if (!_autoSetupLocalAi)
                args += " --no-auto-llm";
            if (_dbPath != null)
                args += $" --db \"{_dbPath}\"";

            var psi = new ProcessStartInfo
            {
                FileName = _exePath,
                Arguments = args,
                WorkingDirectory = Path.GetDirectoryName(_exePath) ?? AppDomain.CurrentDomain.BaseDirectory,
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardInput = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                StandardOutputEncoding = new UTF8Encoding(false),
                StandardErrorEncoding = new UTF8Encoding(false)
            };
            psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";

            _worker = Process.Start(psi);
            if (_worker == null)
                throw new InvalidOperationException($"Failed to start worker process: {_exePath}");
            _workerStdin = new StreamWriter(_worker.StandardInput.BaseStream, new UTF8Encoding(false))
            {
                AutoFlush = true
            };

            var readyLine = _worker.StandardOutput.ReadLine();
            if (string.IsNullOrWhiteSpace(readyLine))
            {
                var err = TryReadStderr();
                KillWorker();
                throw new InvalidOperationException($"PCS_ANPR.exe failed to initialize offline models. {err}".Trim());
            }

            var readyDto = Deserialize<WireResponse>(readyLine);
            if (readyDto == null || !readyDto.Ready)
            {
                var errMsg = readyDto?.Error ?? readyLine;
                KillWorker();
                throw new InvalidOperationException($"PCS_ANPR.exe warm-up failed: {errMsg}");
            }
        }

        private string TryReadStderr()
        {
            try
            {
                if (_worker != null && _worker.HasExited)
                    return _worker.StandardError.ReadToEnd();
            }
            catch { }
            return "";
        }

        private void KillWorker()
        {
            if (_workerStdin != null)
            {
                try { _workerStdin.Dispose(); } catch { }
                _workerStdin = null;
            }
            if (_worker == null) return;
            try
            {
                if (!_worker.HasExited)
                    _worker.Kill();
            }
            catch { }
            try { _worker.Dispose(); } catch { }
            _worker = null;
        }

        public void Dispose()
        {
            lock (_sync)
            {
                if (_disposed) return;
                _disposed = true;
                if (_worker != null && !_worker.HasExited)
                {
                    try
                    {
                        _workerStdin?.WriteLine("{\"action\":\"shutdown\"}");
                        _workerStdin?.Flush();
                        _worker.WaitForExit(1500);
                    }
                    catch { }
                }
                KillWorker();
            }
        }

        private static AnprResult MapResult(string json)
        {
            var dto = Deserialize<WireResponse>(json) ?? new WireResponse();
            var d = dto.Data;
            var ocr = dto.Ocr;
            var det = dto.Detection;

            return new AnprResult
            {
                Success = dto.Success,
                SrNo = dto.SrNo,
                Filename = dto.Filename ?? "",
                Status = dto.Status ?? "",
                TotalPlates = dto.TotalPlates,
                ProcessingMs = dto.ProcessingMs,
                PlateNumber = d?.PlateNumber ?? dto.PlateNumber ?? "",
                FormattedPlate = d?.FormattedPlate ?? dto.FormattedPlate ?? "",
                StateCode = d?.StateCode ?? "",
                RtoCode = d?.RtoCode ?? "",
                Series = d?.Series ?? "",
                Number = d?.Number ?? "",
                PlateLayout = d?.PlateLayout ?? "",
                Confidence = d?.Confidence ?? 0.0,
                DetectionConfidence = d?.DetectionConfidence ?? 0.0,
                OcrConfidence = d?.OcrConfidence ?? 0.0,
                VerificationStatus = d?.VerificationStatus ?? "",
                NeedsReview = det?.NeedsReview ?? false,
                RawText = ocr?.RawText ?? "",
                CorrectedText = ocr?.CorrectedText ?? "",
                Engine = ocr?.Engine ?? "",
                CroppedImageBase64 = dto.CroppedImageBase64 ?? "",
                Error = dto.Error ?? "",
                RawJson = json ?? ""
            };
        }

        private static string Serialize<T>(T obj)
        {
            var ser = new DataContractJsonSerializer(typeof(T));
            using (var ms = new MemoryStream())
            {
                ser.WriteObject(ms, obj);
                return Encoding.UTF8.GetString(ms.ToArray());
            }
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
        private sealed class WorkerRequest
        {
            [DataMember(Name = "id", EmitDefaultValue = false)] public int Id { get; set; }
            [DataMember(Name = "action")] public string Action { get; set; }
            [DataMember(Name = "image_path", EmitDefaultValue = false)] public string ImagePath { get; set; }
            [DataMember(Name = "image_base64", EmitDefaultValue = false)] public string ImageBase64 { get; set; }
            [DataMember(Name = "filename", EmitDefaultValue = false)] public string Filename { get; set; }
            [DataMember(Name = "structured")] public bool Structured { get; set; }
            [DataMember(Name = "with_crop")] public bool WithCrop { get; set; }
            [DataMember(Name = "save_crops")] public bool SaveCrops { get; set; } = true;
            [DataMember(Name = "sr_no", EmitDefaultValue = false)] public int SrNo { get; set; }
            [DataMember(Name = "plate_number", EmitDefaultValue = false)] public string PlateNumber { get; set; }
            [DataMember(Name = "page", EmitDefaultValue = false)] public int Page { get; set; }
            [DataMember(Name = "limit", EmitDefaultValue = false)] public int Limit { get; set; }
            [DataMember(Name = "plate_index")] public int PlateIndex { get; set; }
            [DataMember(Name = "formatted_plate", EmitDefaultValue = false)] public string FormattedPlate { get; set; }
            [DataMember(Name = "state_code", EmitDefaultValue = false)] public string StateCode { get; set; }
            [DataMember(Name = "rto_code", EmitDefaultValue = false)] public string RtoCode { get; set; }
            [DataMember(Name = "series", EmitDefaultValue = false)] public string Series { get; set; }
            [DataMember(Name = "number", EmitDefaultValue = false)] public string Number { get; set; }
            [DataMember(Name = "plate_layout", EmitDefaultValue = false)] public string PlateLayout { get; set; }
            [DataMember(Name = "verification_status", EmitDefaultValue = false)] public string VerificationStatus { get; set; }
            [DataMember(Name = "force", EmitDefaultValue = false)] public bool Force { get; set; }
            [DataMember(Name = "background", EmitDefaultValue = false)] public bool Background { get; set; } = true;
        }

        [DataContract]
        private sealed class WireResponse
        {
            [DataMember(Name = "ready")] public bool Ready { get; set; }
            [DataMember(Name = "success")] public bool Success { get; set; }
            [DataMember(Name = "sr_no")] public int SrNo { get; set; }
            [DataMember(Name = "filename")] public string Filename { get; set; }
            [DataMember(Name = "status")] public string Status { get; set; }
            [DataMember(Name = "total_plates")] public int TotalPlates { get; set; }
            [DataMember(Name = "processing_ms")] public int ProcessingMs { get; set; }
            [DataMember(Name = "plate_number")] public string PlateNumber { get; set; }
            [DataMember(Name = "formatted_plate")] public string FormattedPlate { get; set; }
            [DataMember(Name = "cropped_image_base64")] public string CroppedImageBase64 { get; set; }
            [DataMember(Name = "error")] public string Error { get; set; }
            [DataMember(Name = "data")] public WireData Data { get; set; }
            [DataMember(Name = "ocr")] public WireOcr Ocr { get; set; }
            [DataMember(Name = "detection")] public WireDetection Detection { get; set; }
        }

        [DataContract]
        private sealed class WireData
        {
            [DataMember(Name = "plate_number")] public string PlateNumber { get; set; }
            [DataMember(Name = "formatted_plate")] public string FormattedPlate { get; set; }
            [DataMember(Name = "state_code")] public string StateCode { get; set; }
            [DataMember(Name = "rto_code")] public string RtoCode { get; set; }
            [DataMember(Name = "series")] public string Series { get; set; }
            [DataMember(Name = "number")] public string Number { get; set; }
            [DataMember(Name = "plate_layout")] public string PlateLayout { get; set; }
            [DataMember(Name = "confidence")] public double Confidence { get; set; }
            [DataMember(Name = "detection_confidence")] public double DetectionConfidence { get; set; }
            [DataMember(Name = "ocr_confidence")] public double OcrConfidence { get; set; }
            [DataMember(Name = "verification_status")] public string VerificationStatus { get; set; }
        }

        [DataContract]
        private sealed class WireOcr
        {
            [DataMember(Name = "raw_text")] public string RawText { get; set; }
            [DataMember(Name = "corrected_text")] public string CorrectedText { get; set; }
            [DataMember(Name = "engine")] public string Engine { get; set; }
        }

        [DataContract]
        private sealed class WireDetection
        {
            [DataMember(Name = "needs_review")] public bool NeedsReview { get; set; }
        }
    }
}
