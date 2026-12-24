# Windows OCR as a service for island.py. Request on stdin: "<width> <height> <base64 of 8-bit grey pixels>",
# answer on stdout: one line "=<text>" or "!<error>". Ends when stdin is closed, so it never outlives the app.
$ErrorActionPreference = 'Stop'
$out = New-Object IO.StreamWriter([Console]::OpenStandardOutput(), (New-Object Text.UTF8Encoding $false))
$out.AutoFlush = $true
try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    [void][Windows.Media.Ocr.OcrEngine, Windows.Foundation.UniversalApiContract, ContentType = WindowsRuntime]
    [void][Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType = WindowsRuntime]
    # AsTask(IAsyncOperation<OcrResult>), the only way to wait for a WinRT call in PowerShell 5
    $asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0].MakeGenericMethod([Windows.Media.Ocr.OcrResult])
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
    if ($null -eq $engine) { throw 'Windows has no OCR language installed' }
    $out.WriteLine('=ready ' + $engine.RecognizerLanguage.LanguageTag)
} catch { $out.WriteLine('!' + ($_.Exception.Message -replace '\s+', ' ')); exit 1 }

while ($null -ne ($line = [Console]::In.ReadLine())) {
    try {
        $w, $h, $data = $line.Split(' ')
        $buffer = [System.Runtime.InteropServices.WindowsRuntime.WindowsRuntimeBufferExtensions]::AsBuffer([Convert]::FromBase64String($data))
        $bitmap = [Windows.Graphics.Imaging.SoftwareBitmap]::CreateCopyFromBuffer($buffer, 'Gray8', [int]$w, [int]$h)
        $task = $asTask.Invoke($null, @($engine.RecognizeAsync($bitmap)))
        $text = $task.GetAwaiter().GetResult().Text
        $bitmap.Dispose()
        $out.WriteLine('=' + ($text -replace '\s+', ' '))
    } catch { $out.WriteLine('!' + ($_.Exception.Message -replace '\s+', ' ')) }
}
