"""本機 OCR。只讀已核對的 X 附圖，交給分類器的是候選文字，不能當逐字證據。"""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
# 固定命令，無路徑、網址或貼文插值。每行只傳一張已驗 hash 的 PNG/JPEG。
_OCR = r"""
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Globalization.Language,Windows.Foundation,ContentType=WindowsRuntime]
$asTask=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation' + [char]96 + '1'
} | Select-Object -First 1
function Receive-OcrResult($op,$type) {
    $task=$asTask.MakeGenericMethod($type).Invoke($null,@($op))
    return $task.GetAwaiter().GetResult()
}
$engines=@{}
while ($null -ne ($line=[Console]::ReadLine())) {
    $img=$null
    $stream=$null
    try {
        $tag,$payload=$line.Split(' ',2)
        if (!$engines[$tag]) {
            $lang=[Windows.Globalization.Language]::new($tag)
            $engines[$tag]=[Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
            if (!$engines[$tag]) { $engines[$tag]=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
        }
        $ms=[IO.MemoryStream]::new([Convert]::FromBase64String($payload))
        $stream=[System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($ms)
        $decoder=Receive-OcrResult ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        if ($decoder.PixelWidth * $decoder.PixelHeight -gt 18000000) {throw 'pixels'}
        $img=Receive-OcrResult ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $result=Receive-OcrResult ($engines[$tag].RecognizeAsync($img)) ([Windows.Media.Ocr.OcrResult])
        [Console]::WriteLine((ConvertTo-Json -Compress -InputObject ([string]$result.Text)))
    } catch { [Console]::WriteLine('null') }
    finally {if ($img){$img.Dispose()}; if ($stream){$stream.Dispose()}}
}
"""


def image_bytes(root, lid, media):
    cache = media.get("cache") if isinstance(media, dict) else None
    if not isinstance(cache, dict):
        raise ValueError("圖片待核")
    rel = Path(cache.get("local_path") or "")
    if (not re.fullmatch(r"lead_[a-f0-9]{32}", lid) or len(rel.parts) != 5
            or rel.parts[:4] != ("library", "private", "lead_media", lid)
            or not re.fullmatch(r"[\w-]+\.(?:png|jpe?g)", rel.name, re.I)):
        raise ValueError("未附合規快取")
    folder = root.resolve() / "library/private/lead_media"
    path = root / rel
    if path.resolve() != folder / lid / rel.name or not 0 < path.stat().st_size <= 8_000_000:
        raise ValueError("圖片路徑或大小異常")
    data = path.read_bytes()
    if (not data.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n"))
            or hashlib.sha256(data).hexdigest() != cache.get("sha256")):
        raise ValueError("圖片或雜湊不符")
    return data


def recognize(batch, timeout):
    if os.name != "nt":
        raise OSError("本機未提供 Windows OCR")
    exe = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    payload = b"".join(tag.encode("ascii") + b" " + base64.b64encode(data) + b"\n" for tag, data in batch)
    result = subprocess.run([str(exe), "-NoProfile", "-NonInteractive", "-Command", _OCR],
                            input=payload, capture_output=True, timeout=timeout, check=True,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    lines = result.stdout.decode("utf-8-sig").split("\n")
    values = [json.loads(x) for x in lines if x.strip()]
    if len(values) != len(batch):
        raise ValueError("OCR 回覆無法逐張對帳")
    return values


def attach_images(rows, *, root=ROOT, seconds=90, reader=recognize, cache=None):
    """只附到本輪副本。重放時可傳本次執行專用的內容雜湊快取。"""
    deadline = time.monotonic() + seconds
    batch = []
    cache = {} if cache is None else cache

    def flush():
        if not batch:
            return
        budget = deadline - time.monotonic()
        if budget > 0:
            try:
                result = reader([(tag, data) for _, tag, data in batch], min(budget, 35))
                if len(result) != len(batch):
                    raise ValueError
                for (entry, tag, _), text in zip(batch, result):
                    if isinstance(text, str) and text.strip():
                        entry.update(status="讀到文字", text=text[:1800], truncated=len(text) > 1800)
                        cache[tag, entry["sha256"]] = dict(entry)
                    else:
                        entry.update(status="辨識未得文字")
            except (OSError, ValueError, subprocess.SubprocessError):
                for entry, _, _ in batch:
                    entry.update(status="辨識失敗")
        batch.clear()

    for row in rows:
        if not row.get("media"):
            continue
        row["image_review"] = []
        raw = str(row.get("raw_text") or row.get("title") or "")
        tag = "ja" if re.search("[ぁ-ヿ]", raw) else "zh-Hant-TW" if re.search("[一-鿿]", raw) else "en-US"
        media_list = row["media"] if isinstance(row["media"], list) else [None]
        for media in media_list:
            entry = {"status": "超過時限"}
            row["image_review"].append(entry)
            if not isinstance(media, dict) or media.get("type") != "photo":
                entry.update(status="影片或動圖待看")
                continue
            if time.monotonic() >= deadline:
                continue
            try:
                data = image_bytes(root, row["lead_id"], media)
            except (OSError, ValueError, TypeError, KeyError, RuntimeError):
                entry.update(status="圖片待核")
                continue
            entry.update(sha256=media["cache"]["sha256"])
            key = (tag, entry["sha256"])
            if key in cache:
                entry.update(cache[key])
                continue
            batch.append((entry, tag, data))
            if len(batch) >= 16 or sum(len(job[2]) for job in batch) > 8_000_000:
                flush()
    flush()
