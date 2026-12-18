# PCS Vehicle ANPR — Single Offline `.exe` + AnyCPU C# `.dll`

100% offline Vehicle Number Plate Recognition (`YOLO26n-OBB ONNX` + `OpenCV` + `RapidOCR ONNX` + local `SQLite`) with **zero PyTorch, zero internet, zero browser popup, and zero HTTP ports**.

---

## Files to Share with Client (`anpr_offline/dist/`)

Share these files (no `_internal` folder required):

```text
PCS_ANPR/
├── PCS_ANPR_App.exe # Native Windows Desktop App (double-click to open GUI — no CMD, no browser!)
├── PCS_ANPR.exe     # Standalone single-file offline ANPR engine (CLI + persistent worker)
└── PCS.Anpr.dll     # AnyCPU .NET wrapper DLL (works on 32-bit x86, 64-bit x64, .NET Framework 4.6.1+ & .NET 6/8+)
```

On first run, `anpr_data/vehicles_offline.db` (SQLite) and logs are created automatically alongside `PCS_ANPR.exe` (or at any custom `--db` path you pass).

---

## Option 1: Using `PCS.Anpr.dll` in C# (Recommended)

Add a reference to `PCS.Anpr.dll` in your C# project (works in x86, x64, and AnyCPU builds without crashing):

```csharp
using System;
using PCS.Anpr;

class Program
{
    static void Main()
    {
        // Starts PCS_ANPR.exe silently in persistent worker mode (no CMD window, no browser)
        using (var anpr = new AnprClient(@"C:\PCS_ANPR\PCS_ANPR.exe"))
        {
            // 1. Detect from image path
            AnprResult res = anpr.DetectPlate(@"C:\photos\truck.jpg");
            Console.WriteLine($"SR #{res.SrNo} | Plate: {res.FormattedPlate} | Status: {res.VerificationStatus}");

            // 2. Detect from byte[] (camera frame in memory)
            // byte[] frameBytes = ...;
            // AnprResult res2 = anpr.DetectPlateBytes(frameBytes, "cam1.jpg");

            // 3. Cropped plate Base64 (for PictureBox)
            string base64Crop = res.CroppedImageBase64;

            // 4. Query or manually review saved SQLite records
            string recordJson = anpr.GetBySrNoJson(res.SrNo, structuredOnly: true);
            string searchJson = anpr.SearchByPlateJson(res.PlateNumber);
            AnprResult verified = anpr.SubmitReview(res.SrNo, "MH01EE9714");
        }
    }
}
```

---

## Option 2: Direct Single `.exe` CLI Parameters

You can also invoke `PCS_ANPR.exe` directly from C# `Process.Start`, scripts, or CMD — every command prints clean JSON to `stdout`:

| Command | Purpose |
|---|---|
| `PCS_ANPR.exe --image "C:\truck.jpg"` | Detect plate, save to SQLite, return full JSON |
| `PCS_ANPR.exe --image "C:\truck.jpg" --with-crop` | Full JSON + `cropped_image_base64` |
| `PCS_ANPR.exe --image "C:\truck.jpg" --structured` | Minimal `{sr_no, plate_number, formatted_plate, cropped_image_base64}` |
| `PCS_ANPR.exe --image "C:\truck.jpg" --db "D:\data\my.db"` | Use a custom SQLite database file |
| `PCS_ANPR.exe --get 1` | Fetch saved record `SR NO = 1` |
| `PCS_ANPR.exe --search "WB29A0511"` | Search scan history by plate number |
| `PCS_ANPR.exe --review 1 --plate "MH01EE9714"` | Update & mark a plate as `manually_verified` |
| `PCS_ANPR.exe --health` | Verify offline ONNX + RapidOCR engine readiness |
| `PCS_ANPR.exe --worker` | Persistent silent stdin/stdout JSON-line mode (used by `PCS.Anpr.dll`) |

---

## Optional Local Vision LLM Fallback (`qwen3-vl:2b` via Ollama — 100% Offline)

`PCS_ANPR.exe` uses `YOLO26n-OBB` (`my_model.onnx`) + `RapidOCR` as the fast primary pipeline (`< 1 sec`).  
To add **offline AI visual verification** on tough/riveted/blurry plates (replacing cloud Gemini without internet):

1. Run `anpr_offline/setup_local_llm.ps1` (or install Ollama from `https://ollama.com/download/windows` and run `ollama pull qwen3-vl:2b` once on a PC with 8 GB+ RAM).
2. Afterwards, **no internet is needed** — whenever `RapidOCR` is uncertain (`needs_review`), `PCS_ANPR.exe` automatically queries local Ollama (`http://127.0.0.1:11434`, `qwen3-vl:2b`) on the cropped plate image.
3. If Ollama is not installed on a PC, `PCS_ANPR.exe` cleanly skips it with zero delay and returns the RapidOCR result.
