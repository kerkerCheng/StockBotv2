# Post-deploy check in the production checkout only. No scheduled restart or HTTP write endpoint.
[CmdletBinding()]
param([switch]$CheckOnly)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$python = (Resolve-Path -LiteralPath (Join-Path $root '.venv\Scripts\python.exe')).Path
$arguments = '-X utf8 -m webapp serve --host 127.0.0.1 --port 8790'
$endpoint = 'http://127.0.0.1:8790/api/v1/health'

function Get-StockBotListener {
    $listeners = @(Get-NetTCPConnection -State Listen -LocalPort 8790)
    if ($listeners.Count -ne 1 -or $listeners[0].LocalAddress -ne '127.0.0.1') {
        throw 'Expected one loopback StockBot listener. No changes.'
    }
    $ownerId = $listeners[0].OwningProcess
    $process = Get-Process -Id $ownerId
    $null = $process.Handle # retain a handle to this process while checking its identity
    $row = Get-CimInstance -ClassName Win32_Process -Filter "ProcessId=$ownerId"
    if ($process.HasExited -or $row.CommandLine -notin @("""$python"" $arguments", "$python $arguments")) {
        throw 'This is not the StockBot service of this checkout. No changes.'
    }
    return $process
}

function Get-StockBotHealth {
    $h = Invoke-RestMethod -Uri $endpoint -TimeoutSec 6 -MaximumRedirection 0
    if ($h.status -ne 'ok' -or $h.code.stale -isnot [bool]) { throw 'StockBot health check failed.' }
    return $h
}

function Confirm-StockBotDeployment {
    $branch = git -C $root branch --show-current
    $head = git -C $root rev-parse HEAD
    $remote = git -C $root rev-parse refs/remotes/origin/master
    if ($LASTEXITCODE -ne 0 -or $branch -ne 'master' -or !$head -or $remote -ne $head) {
        throw 'Only a published master checkout can restart the APP.'
    }
    $dirty = git -C $root status --porcelain --untracked-files=all
    if ($LASTEXITCODE -ne 0 -or $dirty) { throw 'Deployment tree is not clean.' }
    return $head
}

Push-Location -LiteralPath $root
try {
    $old = Get-StockBotListener
    $before = Get-StockBotHealth
    if (!$before.code.stale) { Write-Output 'APP current. No restart.'; return }
    # Test the new API while the old listener is still serving.
    & $python -B -X utf8 -c "from webapp.api import create_app; from starlette.testclient import TestClient; h=TestClient(create_app()).get('/api/v1/health').json(); raise SystemExit(0 if h['status']=='ok' and not h['code']['stale'] and h['code']['loaded']['files'] else 1)"
    if ($LASTEXITCODE -ne 0) { throw 'APP preflight failed. Keeping current service.' }
    if ($CheckOnly) { Write-Output 'APP preflight OK. Restart pending.'; return }
    $head = Confirm-StockBotDeployment
    $current = Get-StockBotListener
    if ($old.HasExited -or $current.Id -ne $old.Id -or !(Get-StockBotHealth).code.stale -or
        (Confirm-StockBotDeployment) -ne $head) { throw 'Deployment changed during preflight.' }
    $old.Kill()
    if (!$old.WaitForExit(8000)) { throw 'APP failed to stop.' }
    $started = Start-Process -FilePath $python -ArgumentList $arguments -WorkingDirectory $root -WindowStyle Hidden -PassThru
    for ($i = 0; $i -lt 20; $i++) {
        Start-Sleep -Milliseconds 500
        if ($started.HasExited) { break }
        try { $after = Get-StockBotHealth } catch { continue }
        $live = Get-StockBotListener
        $identity = Get-CimInstance -ClassName Win32_Process -Filter "ProcessId=$($live.Id)"
        if (!$after.code.stale -and ($live.Id -eq $started.Id -or $identity.ParentProcessId -eq $started.Id)) {
            Write-Output "APP updated and healthy. PID $($live.Id)."
            return
        }
        break
    }
    throw 'APP failed deployment verification. Check localhost:8790 immediately.'
} finally {
    Pop-Location
}
