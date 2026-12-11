param([string]$ChannelId)
# Read-only. Ported from the hand-run /tmp/anizay-studio-1120.ps1
# (2026-11-20), which produced storage/live_capture/.../studio-restrictions-
# verified.json against the real Studio UI. This version drops that
# script's `-Navigate` option (which used SendKeys to change the active
# tab's URL -- a mutation of the owner's browser state) and emits JSON
# instead of free text so StudioSurface can parse it without scraping.
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes

$studioWindows = @(Get-Process msedge -ErrorAction SilentlyContinue |
  Where-Object { $_.MainWindowHandle -ne 0 -and $_.MainWindowTitle -match 'Studio' } |
  ForEach-Object { $_ })
if ($studioWindows.Count -ne 1) { throw "expected exactly one Edge Studio window, found $($studioWindows.Count)" }
$proc = $studioWindows[0]

$window = [System.Windows.Automation.AutomationElement]::FromHandle($proc.MainWindowHandle)
$all = $window.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)

$doc = $all | Where-Object { $_.Current.ControlType.ProgrammaticName -eq 'ControlType.Document' } | Select-Object -First 1
$url = $null
if ($doc) {
  $vp = $null
  if ($doc.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp)) { $url = $vp.Current.Value }
}
$expectedPrefix = "https://studio.youtube.com/channel/$ChannelId/videos/short"
if (!$url -or !$url.StartsWith($expectedPrefix)) {
  throw "expected the Shorts tab for channel $ChannelId open in Edge, found: $url"
}

$privacyLabels = @('Privado', 'Público', 'Não listado', 'Agendado', 'Programado')
$emDash = [char]0x2014
$rows = @()
# Real row layout confirmed live against the channel on 2026-11-20 (see git
# history of this file for the exploration transcript that found this --
# three real bugs were caught and fixed this way, not assumed correct):
#   DataItem "Selecionar todos"                 <- header toolbar, NOT a row; must be excluded
#   DataItem "Selecionar <title>"                <- row anchor (the loop starts AT this
#                                                    index, so the anchor's own Name, which
#                                                    still carries the "Selecionar " prefix,
#                                                    must itself be excluded from the
#                                                    restriction-cell fallback below)
#   ... thumbnail DataItem "Miniatura do vídeo: <title> <M:SS> <title> <description>"
#   DataItem "<em dash>" or a real restriction label   <- restriction_cell
#   DataItem "<privacy>"                         <- Privado/Público/Programado/...
#   DataItem "<date> Publicado/Enviado/Programado"
#   DataItem "<view count>"
# Duration is NOT its own cell; it is embedded inside the thumbnail
# DataItem's composite Name and must be extracted with a search, not an
# exact match. Restriction precedes privacy in tree order, not follows it.
# "Programado" (scheduled for a future publish time) is a real privacy-cell
# value, confirmed live against VCZqik6NCGc, scheduled today for 19h BRT.
for ($i = 0; $i -lt $all.Count; $i++) {
  $name = $all[$i].Current.Name
  if ($all[$i].Current.ControlType.ProgrammaticName -eq 'ControlType.DataItem' -and $name -like 'Selecionar *' -and $name -ne 'Selecionar todos') {
    $title = $name.Substring('Selecionar '.Length)
    $duration = $null
    $privacy = $null
    $restriction = $null
    for ($j = $i; $j -lt [Math]::Min($all.Count, $i + 20); $j++) {
      $candidate = $all[$j].Current
      $candidateName = $candidate.Name
      if ($candidate.ControlType.ProgrammaticName -ne 'ControlType.DataItem') { continue }
      if (!$duration -and $candidateName -like 'Miniatura do vídeo:*' -and $candidateName -match '(\d{1,2}:\d{2})') {
        $duration = $Matches[1]
      }
      if (!$privacy -and ($privacyLabels -contains $candidateName)) { $privacy = $candidateName }
      if (!$restriction -and !$privacy -and $candidateName -and $candidateName -ne $title `
          -and $candidateName -notlike 'Miniatura do vídeo:*' -and $candidateName -notlike 'Selecionar *') {
        $restriction = $candidateName
      }
    }
    $rows += [PSCustomObject]@{
      title            = $title
      display_duration = $duration
      privacy          = $privacy
      restriction_cell = $restriction
    }
  }
}
$rows | ConvertTo-Json -Compress
