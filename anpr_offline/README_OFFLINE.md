# PCS Vehicle ANPR — Single Offline `.exe` + AnyCPU C# `.dll`

100% offline Vehicle Number Plate Recognition (`YOLO26n-OBB ONNX` + `OpenCV` + `RapidOCR PP-OCRv4 ONNX` + local `SQLite`) with **zero PyTorch, zero internet, zero browser popup, and zero HTTP ports**.

---

## Files to Share with Client (`anpr_offline/dist/`)

Share these files (no `_internal` folder required):

```text
PCS_ANPR/
├── PCS_ANPR_App.exe # Native Windows Desktop App (double-click to open GUI — no CMD, no browser!)
├── PCS_ANPR.exe     # Standalone single-file offline ANPR engine (CLI + persistent worker)
└── PCS.Anpr.dll     # AnyCPU .NET wrapper DLL (works on 32-bit x86, 64-bit x64, .NET Framework 4.x & .NET 6/8+)
```

On first run, `anpr_data/vehicles_offline.db` (SQLite) and logs are created automatically alongside `PCS_ANPR.exe` (or in `%LOCALAPPDATA%\PCS_ANPR\anpr_data` if the EXE directory is read-only).

---

## Option 1: Using `PCS.Anpr.dll` in C# (Recommended)

Add a reference to `PCS.Anpr.dll` in your C# project and keep `PCS_ANPR.exe` in the same folder:

```csharp
using System;
using PCS.Anpr;

// Keep 1 AnprClient instance alive (e.g. Form1_Load) so every image processes in <1 second
using (var anpr = new AnprClient(@"C:\PCS_ANPR\PCS_ANPR.exe"))
{
    AnprResult res = anpr.DetectPlate(@"C:\photos\truck.jpg");
    Console.WriteLine($"SR #{res.SrNo} | Plate: {res.FormattedPlate} | Status: {res.VerificationStatus}");

    // Query or manually review saved SQLite records
    string recordJson = anpr.GetBySrNoJson(res.SrNo, structuredOnly: true);
    string searchJson = anpr.SearchByPlateJson(res.PlateNumber);
    AnprResult verified = anpr.SubmitReview(res.SrNo, "MH01EE9714");
}
```

---

## Option 2: Direct Single `.exe` CLI Parameters

| Command | Purpose |
|---|---|
| `PCS_ANPR.exe --image "C:\truck.jpg"` | Detect plate, save to SQLite, return full JSON |
| `PCS_ANPR.exe --image "C:\truck.jpg" --with-crop` | Full JSON + `cropped_image_base64` |
| `PCS_ANPR.exe --image "C:\truck.jpg" --structured` | Minimal `{sr_no, plate_number, formatted_plate, cropped_image_base64}` |
| `PCS_ANPR.exe --image "C:\truck.jpg" --db "D:\data\my.db"` | Use a custom SQLite database file |
| `PCS_ANPR.exe --get 1` | Fetch saved record `SR NO = 1` |
| `PCS_ANPR.exe --search "WB29A0511"` | Search scan history by plate number |
| `PCS_ANPR.exe --list` | List recent saved records |
| `PCS_ANPR.exe --review 1 --plate "MH01EE9714"` | Update & mark a plate as `manually_verified` |
| `PCS_ANPR.exe --health` | Verify offline ONNX + PP-OCRv4 engine readiness |
| `PCS_ANPR.exe --worker` | Persistent silent stdin/stdout JSON-line mode (used by `PCS.Anpr.dll`) |
