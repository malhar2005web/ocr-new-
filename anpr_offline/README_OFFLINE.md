# PCS Vehicle ANPR — Standalone Offline Service (.exe)

100% offline Vehicle Number Plate Recognition service built for local Windows PCs with **SQLite storage** (no internet, no PostgreSQL, no Python installation required on the client machine).

---

## Folder Structure After Build

Copy the entire `anpr_offline/dist/PCS_ANPR_Service/` folder to the client's Windows PC:

```text
PCS_ANPR_Service/
├── PCS_ANPR_Service.exe
├── _internal/               # Bundled Python, YOLO26n-OBB, RapidOCR ONNX, OpenCV
└── anpr_data/               # Auto-created on first launch
    ├── vehicles_offline.db  # Local SQLite database
    ├── anpr_service.log
    └── storage/             # Saved original & cropped plate images
```

---

## How to Run on Client PC

Double-click `PCS_ANPR_Service.exe` (or start it automatically in the background from your C# app).

- Service URL: `http://127.0.0.1:8050`
- Optional environment variables before starting:
  - `ANPR_HOST=127.0.0.1`
  - `ANPR_PORT=8050`

---

## API Endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/health` | Check if offline engine and YOLO/OCR models are loaded |
| `POST` | `/api/v1/vehicles/detect` | Upload vehicle image (`multipart/form-data`, key: `file`) |
| `POST` | `/api/v1/vehicles/upload` | Alias for `/detect` |
| `GET` | `/api/v1/vehicles/{sr_no}/structured` | Get `sr_no`, `plate_number`, `formatted_plate`, `cropped_image_base64` |
| `GET` | `/api/v1/vehicles/{sr_no}/crop` | Get cropped plate PNG (`?format=base64` for JSON) |
| `GET` | `/api/v1/vehicles/{sr_no}/original` | Get original uploaded photo |
| `GET` | `/api/v1/vehicles/{sr_no}` | Full ANPR JSON record |
| `GET` | `/api/v1/vehicles/plate/{plate_number}` | Search scan history by registration number |
| `POST` | `/api/v1/vehicles/{sr_no}/review` | Manually update/verify extracted plate fields |

---

## C# (.NET) Integration Example

```csharp
using System;
using System.Diagnostics;
using System.IO;
using System.Net.Http;
using System.Text.Json;
using System.Threading.Tasks;

public class OfflineAnprClient
{
    private static readonly HttpClient _http = new HttpClient
    {
        BaseAddress = new Uri("http://127.0.0.1:8050"),
        Timeout = TimeSpan.FromSeconds(30)
    };

    // Optional: auto-start PCS_ANPR_Service.exe hidden when your C# app launches
    public static Process StartServiceIfNotRunning(string exePath)
    {
        var psi = new ProcessStartInfo
        {
            FileName = exePath,
            WorkingDirectory = Path.GetDirectoryName(exePath),
            UseShellExecute = false,
            CreateNoWindow = true,
            WindowStyle = ProcessWindowStyle.Hidden
        };
        return Process.Start(psi);
    }

    // Upload image and get detected plate + sr_no immediately
    public static async Task<string> DetectPlateJsonAsync(string imagePath)
    {
        using var form = new MultipartFormDataContent();
        using var fileStream = File.OpenRead(imagePath);
        using var fileContent = new StreamContent(fileStream);
        form.Add(fileContent, "file", Path.GetFileName(imagePath));

        var response = await _http.PostAsync("/api/v1/vehicles/detect", form);
        response.EnsureSuccessStatusCode();
        return await response.Content.ReadAsStringAsync();
    }

    // Fetch minimal structured JSON (plate_number, formatted_plate, cropped_image_base64)
    public static async Task<string> GetStructuredPlateAsync(int srNo)
    {
        var response = await _http.GetAsync($"/api/v1/vehicles/{srNo}/structured");
        response.EnsureSuccessStatusCode();
        return await response.Content.ReadAsStringAsync();
    }
}
```
