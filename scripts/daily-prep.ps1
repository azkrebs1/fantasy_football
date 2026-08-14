<#
.SYNOPSIS
  Daily pre-draft refresh. Writes a dated report into research/daily/.

.DESCRIPTION
  Runs `ffh prep`, which refreshes the board from ESPN, re-forecasts the
  undeclared keepers, runs scenario drafts, and reports what changed since the
  previous run. Output goes to a dated file so the diffs accumulate into a
  record you can read back through.

  This only runs while the machine is awake. A sleeping laptop runs nothing:
  no scheduled task, cron job, or background process fires until it wakes.
  Registering the task with -StartWhenAvailable (below) makes it catch up on
  the next wake rather than skipping the day entirely.

  Note for editors: this file is deliberately ASCII-only and avoids backticks
  in string literals. PowerShell treats the backtick as its escape character,
  so a markdown code fence written with double quotes breaks the parser, and
  non-ASCII punctuation is mangled when the file is read as ANSI.

.EXAMPLE
  .\scripts\daily-prep.ps1

.EXAMPLE
  # Register to run daily at 9am. Run once, from the project root.
  # Remove with: Unregister-ScheduledTask -TaskName "ffh-daily-prep" -Confirm:$false
  $action  = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$PWD\scripts\daily-prep.ps1`"" -WorkingDirectory $PWD
  $trigger = New-ScheduledTaskTrigger -Daily -At 9am
  $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable
  Register-ScheduledTask -TaskName "ffh-daily-prep" -Action $action -Trigger $trigger -Settings $settings -Description "ffh pre-draft refresh"
#>

$ErrorActionPreference = "Stop"
Set-Location -Path (Split-Path -Parent $PSScriptRoot)

$outDir = Join-Path $PWD "research\daily"
if (-not (Test-Path $outDir)) { New-Item -ItemType Directory -Path $outDir | Out-Null }

$stamp   = Get-Date -Format "yyyy-MM-dd_HHmm"
$outFile = Join-Path $outDir "$stamp-prep.md"
$fence   = [char]0x60 + [char]0x60 + [char]0x60

$header = "# Pre-draft refresh - " + (Get-Date -Format 'yyyy-MM-dd HH:mm')
$header | Out-File -FilePath $outFile -Encoding utf8
""      | Out-File -FilePath $outFile -Encoding utf8 -Append
$fence  | Out-File -FilePath $outFile -Encoding utf8 -Append

try {
    # ESPN and Sleeper both go through the disk cache, so this stays cheap on
    # the network even run daily.
    uv run ffh prep --scenarios 250 2>&1 | Out-File -FilePath $outFile -Encoding utf8 -Append
} catch {
    ("FAILED: " + $_.Exception.Message) | Out-File -FilePath $outFile -Encoding utf8 -Append
    # By far the most likely cause: ESPN cookies expired. They rotate on logout.
    "If this is a 401, refresh ESPN_S2 and SWID in .env." | Out-File -FilePath $outFile -Encoding utf8 -Append
}

$fence | Out-File -FilePath $outFile -Encoding utf8 -Append
Write-Output ("wrote " + $outFile)
