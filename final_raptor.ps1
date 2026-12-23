# final_raptor.ps1 - Reinicio + regenera los 2 artefactos RAPTOR con la plantilla final + verifica
$root = 'C:\Users\rafae\.cline\data\workspaces\chat\redteam-plan'
$out = Join-Path $root 'final_raptor_out.txt'
Remove-Item -LiteralPath $out -ErrorAction SilentlyContinue

& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $root 'restart_heal.ps1')
Start-Sleep -Seconds 3

foreach ($id in 12, 29) {
    try {
        $r = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:8000/api/tests/$id/regenerate" -Method POST -ContentType 'application/json' -Body '{}' -TimeoutSec 30
        $o = $r.Content | ConvertFrom-Json
        "REGEN $id -> 201 artifact=$($o.id)" | Out-File -FilePath $out -Encoding utf8 -Append
    } catch {
        "REGEN $id -> ERROR: $($_.Exception.Message)" | Out-File -FilePath $out -Encoding utf8 -Append
    }
}
$ok1 = (Select-String -Path (Join-Path $root 'artifacts\plan_1\test_12_raptor_run.py') -Pattern 'input=mission_text').Count
$ok2 = (Select-String -Path (Join-Path $root 'artifacts\plan_2\test_12_raptor_run.py') -Pattern 'VERIFICADA por el operador').Count
"FINAL: stdin-mission(plan1)=$ok1 autorizacion-verificada(plan2)=$ok2" | Out-File -FilePath $out -Encoding utf8 -Append
"FINAL_DONE" | Out-File -FilePath $out -Encoding utf8 -Append
