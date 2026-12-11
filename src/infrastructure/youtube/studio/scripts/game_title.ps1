param([string]$VideoId, [string]$GameTitle, [switch]$Save)
# Ported from the hand-run /tmp/anizay-game-set.ps1 (2026-11-20), which set
# the game title on a real video and confirmed it saved
# ("Alterações salvas"). Generalized here: the original hardcoded
# "Arma Reforger"; this one takes -GameTitle so it works for any game (the
# plan's game-agnosticism requirement). Without -Save it only reads the
# current value and does not type or click anything -- that path was not
# separately re-verified this session and should be treated as read-only
# best-effort, not a confirmed contract, until it is.
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes

$studioWindows = @(Get-Process msedge -ErrorAction SilentlyContinue |
  Where-Object { $_.MainWindowHandle -ne 0 -and $_.MainWindowTitle -match 'Studio' } |
  ForEach-Object { $_ })
if ($studioWindows.Count -ne 1) { throw "expected exactly one Edge Studio window, found $($studioWindows.Count)" }
$proc = $studioWindows[0]
$window = [System.Windows.Automation.AutomationElement]::FromHandle($proc.MainWindowHandle)

function Get-Elements { $window.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition) }
function Get-Control([string]$Type, [string]$Name) {
  Get-Elements | Where-Object { $_.Current.ControlType.ProgrammaticName -eq $Type -and $_.Current.Name -eq $Name } | Select-Object -First 1
}
function Invoke-Control($Control) { $Control.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke() }

$doc = Get-Elements | Where-Object { $_.Current.ControlType.ProgrammaticName -eq 'ControlType.Document' } | Select-Object -First 1
$url = $null
if ($doc) { $vp = $null; if ($doc.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp)) { $url = $vp.Current.Value } }
$expected = "https://studio.youtube.com/video/$VideoId/edit"
if ($url -ne $expected) { throw "Unexpected Studio target: $url (expected $expected)" }

$expand = Get-Control 'ControlType.Button' 'Exibir configurações avançadas'
if ($expand) { Invoke-Control $expand; Start-Sleep -Milliseconds 700 }

$field = Get-Control 'ControlType.Edit' 'Título do jogo (opcional)'
if (!$field) { throw 'Unable to find the game title field' }
$valuePattern = $field.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
$current = $valuePattern.Current.Value

if (!$Save) {
  [PSCustomObject]@{ video_id = $VideoId; current_game_title = $current } | ConvertTo-Json -Compress
  return
}

if (!$GameTitle) { throw '-GameTitle is required with -Save' }

$shell = New-Object -ComObject WScript.Shell
if (!$shell.AppActivate($proc.Id)) { throw 'Could not focus the Studio window' }
$field.SetFocus()
$focused = [System.Windows.Automation.AutomationElement]::FocusedElement
if ($focused.Current.Name -ne 'Título do jogo (opcional)') { throw 'Game title field did not receive focus' }
$shell.SendKeys('^a')
$shell.SendKeys($GameTitle)
Start-Sleep -Seconds 3

$option = Get-Elements | Where-Object {
  $_.Current.Name -eq $GameTitle -and $_.Current.ControlType.ProgrammaticName -in @('ControlType.ListItem', 'ControlType.Button', 'ControlType.DataItem')
} | Select-Object -First 1
if (!$option) { throw "Exact game option '$GameTitle' was not found in the suggestion list" }
Invoke-Control $option
Start-Sleep -Milliseconds 450

$saveButton = Get-Control 'ControlType.Button' 'Salvar'
if (!$saveButton -or !$saveButton.Current.IsEnabled) { throw 'Save button is not available/enabled' }
Invoke-Control $saveButton
Start-Sleep -Seconds 2

$confirmed = (Get-Elements | Where-Object { $_.Current.Name -like 'Alterações salvas*' }).Count -gt 0
[PSCustomObject]@{ video_id = $VideoId; set_game_title = $GameTitle; confirmed_saved = $confirmed } | ConvertTo-Json -Compress
