param(
    [string]$Distro = 'Ubuntu-24.04',
    [string]$Projeto = '/home/ronan/Projects/YouTube-Automation-System',
    [switch]$LimparStorage,
    [switch]$Simular,
    [switch]$Yes
)
<#
Devolve ao C: o espaco que o WSL ja liberou por dentro.

O WSL guarda tudo num arquivo unico (ext4.vhdx) que cresce e nao encolhe sozinho: apagar arquivos
dentro do WSL nao devolve nada ao C:. Este script (rodar no WINDOWS, nao dentro do WSL):
  1. opcional (-LimparStorage): apaga os arquivos grandes regeneraveis do storage do projeto
     (mp4 e audio.wav com mais de 50 MB em storage/live_sessions: VODs baixados, renders, pecas);
     NAO apaga estado, pacotes, recibos, capas, analises nem o historico;
  2. desliga o WSL (wsl --shutdown) e compacta o ext4.vhdx com o diskpart;
  3. mostra o espaco do C: antes e depois.

Precisa de administrador (pede elevacao sozinho). O wsl --shutdown derruba qualquer sessao aberta no WSL,
inclusive o Claude Code: rode com tudo salvo e fechado.

Uso (PowerShell):
  powershell -ExecutionPolicy Bypass -File compactar_wsl.ps1                 # so compacta
  powershell -ExecutionPolicy Bypass -File compactar_wsl.ps1 -LimparStorage  # apaga os pesados e compacta
  powershell -ExecutionPolicy Bypass -File compactar_wsl.ps1 -Simular        # mostra o que faria, sem mudar nada
  -Yes pula as confirmacoes. -Distro e -Projeto ajustam a distribuicao e a pasta do projeto.
#>

$ErrorActionPreference = 'Stop'

function Say([string]$mensagem) {
    Write-Host ("[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $mensagem)
}

function Confirmar([string]$pergunta) {
    if ($Yes) { return $true }
    $resposta = Read-Host ($pergunta + ' (s/N)')
    return $resposta -match '^(s|S|y|Y)'
}

function GB([double]$bytes) { return [math]::Round($bytes / 1GB, 1) }

# --- 1. administrador -------------------------------------------------------------------------
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
$admin = $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin -and -not $Simular) {
    Say 'Pedindo permissao de administrador...'
    $argumentos = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"{0}"' -f $PSCommandPath),
                    '-Distro', ('"{0}"' -f $Distro), '-Projeto', ('"{0}"' -f $Projeto))
    if ($LimparStorage) { $argumentos += '-LimparStorage' }
    if ($Yes) { $argumentos += '-Yes' }
    Start-Process -FilePath 'powershell.exe' -ArgumentList $argumentos -Verb RunAs
    exit
}

# --- 2. localizar o disco virtual -------------------------------------------------------------
$vhdx = $null
Get-ChildItem 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss' | ForEach-Object {
    $p = Get-ItemProperty $_.PSPath
    if ($p.DistributionName -eq $Distro) { $script:vhdx = Join-Path $p.BasePath 'ext4.vhdx' }
}
if (-not $vhdx -or -not (Test-Path $vhdx)) {
    throw "Nao achei o ext4.vhdx da distribuicao '$Distro'. Use -Distro com o nome de 'wsl -l -v'."
}
$tamanhoAntes = (Get-Item $vhdx).Length
$livreAntes = (Get-PSDrive C).Free
Say ("Distribuicao: {0}" -f $Distro)
Say ("Disco virtual: {0} ({1} GB)" -f $vhdx, (GB $tamanhoAntes))
Say ("C: livre antes: {0} GB" -f (GB $livreAntes))
if ($Simular) { Say 'MODO SIMULACAO: nada sera apagado, desligado ou compactado.' }

# --- 3. opcional: apagar o que e pesado e regeneravel ------------------------------------------
if ($LimparStorage) {
    $pasta = "$Projeto/storage/live_sessions"
    $emUso = (& wsl.exe -d $Distro -- bash -c "pgrep -f '[s]rc.interfaces.cli.main' >/dev/null && echo SIM || echo NAO") | Select-Object -First 1
    if ("$emUso".Trim() -eq 'SIM') {
        throw 'Ha um comando do projeto rodando no WSL (download, render ou publicacao). Espere terminar.'
    }
    $lista = & wsl.exe -d $Distro -- bash -c "find '$pasta' -type f -size +50M \( -name '*.mp4' -o -name 'audio.wav' \) -printf '%s %p\n' 2>/dev/null"
    $linhas = @($lista | Where-Object { $_ -match '^\d+ ' })
    $total = 0
    foreach ($linha in $linhas) { $total += [double]($linha -split ' ', 2)[0] }
    Say ("Arquivos grandes regeneraveis: {0} ({1} GB)" -f $linhas.Count, (GB $total))
    $linhas | ForEach-Object { '   ' + ($_ -split ' ', 2)[1] }
    if ($linhas.Count -gt 0 -and -not $Simular) {
        if (Confirmar 'Apagar esses arquivos? Os VODs voltam a ser baixados do canal quando preciso') {
            & wsl.exe -d $Distro -- bash -c "find '$pasta' -type f -size +50M \( -name '*.mp4' -o -name 'audio.wav' \) -delete"
            Say 'Arquivos apagados.'
        } else {
            Say 'Limpeza do storage ignorada.'
        }
    }
}

# --- 4. desligar o WSL e compactar -------------------------------------------------------------
if ($Simular) {
    Say 'Faria: wsl --shutdown; diskpart (select vdisk, attach readonly, compact vdisk, detach); medir de novo.'
    exit
}
if (-not (Confirmar 'Desligar o WSL agora (derruba o Claude Code e qualquer terminal do WSL) e compactar')) {
    Say 'Cancelado. Nada foi desligado.'
    exit
}

$roteiro = Join-Path $env:TEMP 'compactar_wsl_diskpart.txt'
$desanexar = Join-Path $env:TEMP 'compactar_wsl_detach.txt'
@("select vdisk file=`"$vhdx`"", 'attach vdisk readonly', 'compact vdisk', 'detach vdisk', 'exit') |
    Set-Content -Path $roteiro -Encoding ASCII
@("select vdisk file=`"$vhdx`"", 'detach vdisk', 'exit') | Set-Content -Path $desanexar -Encoding ASCII

# O Claude Code (e qualquer app que use o WSL) sobe o WSL de novo em segundos e o diskpart nao consegue
# compactar um disco em uso. Por isso: desliga e tenta na mesma hora, varias vezes. Se continuar falhando,
# feche o Claude Code e os terminais do WSL e rode de novo.
$compactou = $false
try {
    for ($tentativa = 1; $tentativa -le 6 -and -not $compactou; $tentativa++) {
        Say ("Tentativa {0} de 6: desligando o WSL e compactando (pode levar varios minutos; nao feche esta janela)..." -f $tentativa)
        & wsl.exe --shutdown
        Start-Sleep -Seconds 2
        $saida = & diskpart.exe /s $roteiro 2>&1 | Out-String
        $saida.Trim() | Write-Host
        if ($LASTEXITCODE -eq 0 -and $saida -match '100\s*(percent|por cento|%)') {
            $compactou = $true
        } else {
            Say 'O disco estava em uso (algum programa reabriu o WSL). Tentando de novo...'
            & diskpart.exe /s $desanexar | Out-Null
        }
    }
} finally {
    # garante que o disco nao fica preso, mesmo se algo falhar no meio
    & diskpart.exe /s $desanexar | Out-Null
    Remove-Item $roteiro, $desanexar -ErrorAction SilentlyContinue
}
if (-not $compactou) {
    Say 'NAO consegui compactar: o disco continuou em uso. Feche o Claude Code e os terminais do WSL e rode de novo.'
}

# --- 5. resultado ------------------------------------------------------------------------------
$tamanhoDepois = (Get-Item $vhdx).Length
$livreDepois = (Get-PSDrive C).Free
Say ("Disco virtual: {0} GB -> {1} GB" -f (GB $tamanhoAntes), (GB $tamanhoDepois))
Say ("C: livre: {0} GB -> {1} GB (recuperou {2} GB)" -f (GB $livreAntes), (GB $livreDepois), (GB ($livreDepois - $livreAntes)))
Say 'Pronto. Pode abrir o WSL normalmente.'
