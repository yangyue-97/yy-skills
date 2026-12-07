# skill-zip-publish
#
# 一条命令完成：本地 skills 目录 -> skills.zip -> 编码修复 -> 规范预检查 -> 上传到 skill overlay 接口
#
# 用法示例：
#   .\publish.ps1 -NoUpload
#   .\publish.ps1 -Cookie "wps_sid=xxx; csrf=yyy"
#   .\publish.ps1 -SaveCookie -Cookie "wps_sid=xxx; csrf=yyy"
#   .\publish.ps1 -Watch
#
# 退出码：0 成功；1 预检查不通过；2 配置/工具/环境错误；3 上传失败

[CmdletBinding()]
param(
    [string]$SkillsDir = "",
    [string]$BinDir = "",
    [string]$OutDir = "",
    [string]$Endpoint = "https://copilot-api.wps.cn/office/v5/ai/cowork/debug/skill-overlays",
    [string]$Cookie = "",
    [string]$CookieFile = "",
    [switch]$SaveCookie,
    [switch]$NoUpload,
    [switch]$Watch,
    [int]$QuietSeconds = 3,
    [int]$MaxDiagnostics = 10,
    [string]$NodeExe = ""
)

$ErrorActionPreference = 'Stop'

try {
    [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
    $OutputEncoding = [System.Text.UTF8Encoding]::new($false)
} catch { }

Add-Type -AssemblyName System.IO.Compression -ErrorAction Stop
Add-Type -AssemblyName System.IO.Compression.FileSystem -ErrorAction Stop

$script:ExcludeDirNames = @('__pycache__', '.git', '.svn', 'node_modules', '.idea', '.vscode', '.vs')
$script:ExcludeFileNames = @('.DS_Store', 'Thumbs.db', 'desktop.ini')
$script:ExcludeExt = @('.pyc', '.zip', '.tmp', '.log', '.pdb')

function Write-Step {
    param([string]$Message)
    Write-Host ""
    Write-Host "==> $Message" -ForegroundColor Cyan
}

function Write-Detail {
    param([string]$Message)
    Write-Host "    $Message" -ForegroundColor DarkGray
}

function Write-Ok {
    param([string]$Message)
    Write-Host "    $Message" -ForegroundColor Green
}

function Write-Warn {
    param([string]$Message)
    Write-Host "    $Message" -ForegroundColor Yellow
}

function Write-Err {
    param([string]$Message)
    Write-Host "    $Message" -ForegroundColor Red
}

# 运行外部命令：stdout 单独捕获，stderr 落临时文件，避免污染 JSON 解析
function Invoke-NativeJson {
    param(
        [Parameter(Mandatory = $true)][string]$Exe,
        [Parameter(Mandatory = $true)][string[]]$Arguments
    )

    $errFile = [System.IO.Path]::GetTempFileName()
    $previousEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'   # 原生命令写 stderr 不应终止脚本
    try {
        $stdout = & $Exe @Arguments 2> $errFile | Out-String
        $code = $LASTEXITCODE
        $stderr = ''
        if (Test-Path $errFile) {
            $stderr = (Get-Content -Path $errFile -Raw -ErrorAction SilentlyContinue)
        }
        $parsed = $null
        if ($stdout -and $stdout.Trim().Length -gt 0) {
            try { $parsed = $stdout | ConvertFrom-Json } catch { $parsed = $null }
        }
        return [pscustomobject]@{
            ExitCode = $code
            StdOut   = $stdout
            StdErr   = $stderr
            Json     = $parsed
        }
    } finally {
        $ErrorActionPreference = $previousEap
        Remove-Item -Path $errFile -Force -ErrorAction SilentlyContinue
    }
}

function Test-Excluded {
    param([string]$RelativePath, [string]$FileName)

    if ($script:ExcludeFileNames -contains $FileName) { return $true }
    $ext = [System.IO.Path]::GetExtension($FileName)
    if ($ext -and ($script:ExcludeExt -contains $ext.ToLowerInvariant())) { return $true }
    foreach ($seg in $RelativePath.Split('/')) {
        if ($script:ExcludeDirNames -contains $seg) { return $true }
    }
    return $false
}

# 按 skills/<skill_name>/... 结构重新打包（不依赖本地 zip 工具，条目名强制 UTF-8）
function New-SkillsZip {
    param(
        [Parameter(Mandatory = $true)][string]$SkillsRoot,
        [Parameter(Mandatory = $true)][string]$ZipPath
    )

    $root = (Resolve-Path -LiteralPath $SkillsRoot).Path.TrimEnd('\')
    if (Test-Path -LiteralPath $ZipPath) {
        Remove-Item -LiteralPath $ZipPath -Force
    }
    if (-not (Test-Path -LiteralPath (Split-Path -Parent $ZipPath))) {
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $ZipPath) | Out-Null
    }

    $entries = 0
    $bytes = 0
    $skipped = New-Object System.Collections.ArrayList

    $stream = [System.IO.File]::Open($ZipPath, [System.IO.FileMode]::CreateNew, [System.IO.FileAccess]::ReadWrite)
    try {
        $archive = New-Object System.IO.Compression.ZipArchive($stream, [System.IO.Compression.ZipArchiveMode]::Create, $true)
        try {
            $files = Get-ChildItem -LiteralPath $root -Recurse -File -Force
            foreach ($file in $files) {
                $relative = $file.FullName.Substring($root.Length + 1).Replace('\', '/')
                if (Test-Excluded -RelativePath $relative -FileName $file.Name) {
                    [void]$skipped.Add($relative)
                    continue
                }
                $entryName = 'skills/' + $relative
                $entry = $archive.CreateEntry($entryName, [System.IO.Compression.CompressionLevel]::Optimal)
                try { $entry.LastWriteTime = $file.LastWriteTime } catch { }
                $entryStream = $entry.Open()
                try {
                    $source = [System.IO.File]::OpenRead($file.FullName)
                    try { $source.CopyTo($entryStream) } finally { $source.Dispose() }
                } finally {
                    $entryStream.Dispose()
                }
                $entries++
                $bytes += $file.Length
            }
        } finally {
            $archive.Dispose()
        }
    } finally {
        $stream.Dispose()
    }

    return [pscustomobject]@{
        Entries = $entries
        SourceBytes = $bytes
        Skipped = $skipped
        ZipBytes = (Get-Item -LiteralPath $ZipPath).Length
    }
}

function Resolve-NodeExe {
    param([string]$Explicit)

    if ($Explicit -and (Test-Path -LiteralPath $Explicit)) { return $Explicit }

    $fromPath = Get-Command node -ErrorAction SilentlyContinue
    if ($fromPath) { return $fromPath.Source }

    $runtime = Join-Path $HOME '.dsh\dsh-runtimes'
    if (Test-Path -LiteralPath $runtime) {
        $candidates = Get-ChildItem -LiteralPath $runtime -Directory -ErrorAction SilentlyContinue |
            ForEach-Object { Join-Path $_.FullName 'dependencies\node\bin\node.exe' } |
            Where-Object { Test-Path -LiteralPath $_ }
        if ($candidates) { return @($candidates)[0] }
    }

    return $null
}

function Get-CookieValue {
    param([string]$Inline, [string]$File)

    if ($Inline -and $Inline.Trim().Length -gt 0) { return $Inline.Trim() }
    if ($env:LINGXI_COOKIE -and $env:LINGXI_COOKIE.Trim().Length -gt 0) { return $env:LINGXI_COOKIE.Trim() }
    if ($File -and (Test-Path -LiteralPath $File)) {
        $text = (Get-Content -LiteralPath $File -Raw -Encoding UTF8).Trim()
        if ($text.Length -gt 0) { return $text }
    }
    return $null
}

function Get-TreeSnapshot {
    param([string]$Root)

    $sb = New-Object System.Text.StringBuilder
    Get-ChildItem -LiteralPath $Root -Recurse -File -Force |
        Sort-Object FullName |
        ForEach-Object { [void]$sb.Append($_.FullName).Append('|').Append($_.Length).Append('|').Append($_.LastWriteTimeUtc.Ticks).Append("`n") }
    $text = $sb.ToString()
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $hash = $sha.ComputeHash([System.Text.Encoding]::UTF8.GetBytes($text))
    } finally {
        $sha.Dispose()
    }
    return ([System.BitConverter]::ToString($hash)).Replace('-', '')
}

function Invoke-PublishOnce {
    param([hashtable]$Config)

    $exeCheck = Join-Path $Config.BinDir 'skill-zip-check-windows-amd64.exe'
    $exeFix = Join-Path $Config.BinDir 'skill-zip-fix-windows-amd64.exe'

    Write-Step "1/4 校验环境"
    if (-not (Test-Path -LiteralPath $Config.SkillsDir)) {
        Write-Err "skills 目录不存在：$($Config.SkillsDir)"
        return 2
    }
    if (-not (Test-Path -LiteralPath $exeCheck)) {
        Write-Err "找不到检查器：$exeCheck"
        return 2
    }
    if (-not (Test-Path -LiteralPath $exeFix)) {
        Write-Err "找不到修复器：$exeFix"
        return 2
    }
    $skillDirs = Get-ChildItem -LiteralPath $Config.SkillsDir -Directory -Force
    $withSkillMd = @($skillDirs | Where-Object { Test-Path -LiteralPath (Join-Path $_.FullName 'SKILL.md') })
    Write-Detail "skills 目录：$($Config.SkillsDir)"
    Write-Detail "输出目录  ：$($Config.OutDir)"
    Write-Detail ("技能目录  ：{0} 个（含 SKILL.md 的 {1} 个）" -f $skillDirs.Count, $withSkillMd.Count)
    if ($withSkillMd.Count -eq 0) {
        Write-Err "该目录下没有任何含 SKILL.md 的子目录，检查 -SkillsDir 是否指到了 skills 这一层。"
        return 2
    }
    $missing = @($skillDirs | Where-Object { -not (Test-Path -LiteralPath (Join-Path $_.FullName 'SKILL.md')) })
    foreach ($m in $missing) { Write-Warn "缺少 SKILL.md：$($m.Name)（会被检查器判为不合规）" }

    Write-Step "2/4 打包 skills.zip"
    $zipPath = Join-Path $Config.OutDir $Config.ZipName
    $built = New-SkillsZip -SkillsRoot $Config.SkillsDir -ZipPath $zipPath
    Write-Ok ("已生成 {0}（{1} 个条目，源文件 {2:N1} KiB，压缩后 {3:N1} KiB）" -f $zipPath, $built.Entries, ($built.SourceBytes / 1KB), ($built.ZipBytes / 1KB))
    if ($built.Skipped.Count -gt 0) {
        Write-Warn ("已跳过 {0} 个无关文件（{1}）" -f $built.Skipped.Count, (($built.Skipped | Select-Object -First 5) -join ', '))
    }
    if ($built.ZipBytes -gt 20MB) {
        Write-Err "压缩包超过 20 MiB 上限，服务端会拒绝。"
        return 1
    }

    Write-Step "3/4 修复编码并预检查"
    $fixedPath = Join-Path $Config.OutDir $Config.FixedZipName
    if (Test-Path -LiteralPath $fixedPath) { Remove-Item -LiteralPath $fixedPath -Force }

    $fixResult = Invoke-NativeJson -Exe $exeFix -Arguments @('--json', '--overwrite', '--output', $fixedPath, $zipPath)
    $candidate = $zipPath
    $fixStatus = ''
    $fixedCount = 0
    if ($fixResult.Json) {
        $fixStatus = [string]$fixResult.Json.status
        if ($fixResult.Json.stats -and $fixResult.Json.stats.repaired_path_entries) {
            $fixedCount = [int]$fixResult.Json.stats.repaired_path_entries
        }
        $createdOutput = $false
        if ($fixResult.Json.PSObject.Properties['output_created']) { $createdOutput = [bool]$fixResult.Json.output_created }
        if ($createdOutput -and (Test-Path -LiteralPath $fixedPath)) {
            $candidate = $fixedPath
            Write-Ok ("编码修复完成：修复 {0} 个条目，产物 {1}" -f $fixedCount, $fixedPath)
        } else {
            Write-Ok "编码无需修复，直接使用原始压缩包。"
        }
    } else {
        Write-Warn "修复器未返回可解析 JSON（exit=$($fixResult.ExitCode)），继续用原包检查。"
        if ($fixResult.StdErr) { Write-Detail $fixResult.StdErr.Trim() }
    }
    if ($fixStatus) { Write-Detail "fixer status: $fixStatus" }

    $checkResult = Invoke-NativeJson -Exe $exeCheck -Arguments @('--json', $candidate)
    $report = [ordered]@{
        time       = (Get-Date).ToString('s')
        skillsDir  = $Config.SkillsDir
        zip        = $candidate
        entries    = $built.Entries
        zipBytes   = $built.ZipBytes
        fixStatus  = $fixStatus
        fixedCount = $fixedCount
        check      = $null
        upload     = $null
    }

    if (-not $checkResult.Json) {
        Write-Err "检查器未返回可解析 JSON（exit=$($checkResult.ExitCode)）。"
        if ($checkResult.StdOut) { Write-Detail $checkResult.StdOut.Trim() }
        if ($checkResult.StdErr) { Write-Detail $checkResult.StdErr.Trim() }
        return 2
    }

    $check = $checkResult.Json
    $report.check = [ordered]@{
        status      = [string]$check.status
        valid       = [bool]$check.valid
        skills      = @($check.skills)
        diagnostics = @($check.diagnostics).Count
    }

    if ($checkResult.ExitCode -ne 0 -or -not $check.valid) {
        $diags = @($check.diagnostics)
        Write-Err ("预检查不通过：{0} 个问题（status={1}）" -f $diags.Count, $check.status)
        $index = 0
        foreach ($d in $diags) {
            if ($index -ge $Config.MaxDiagnostics) {
                Write-Detail ("…其余 {0} 条见报告 {1}" -f ($diags.Count - $Config.MaxDiagnostics), $Config.ReportPath)
                break
            }
            $index++
            $entryText = ''
            if ($d.PSObject.Properties['entry'] -and $d.entry) { $entryText = " [$($d.entry)]" }
            Write-Host ("    {0}. [{1}]{2}" -f $index, $d.code, $entryText) -ForegroundColor Red
            if ($d.reason) { Write-Host ("       原因：{0}" -f $d.reason) -ForegroundColor Gray }
            if ($d.fix) { Write-Host ("       处理：{0}" -f $d.fix) -ForegroundColor Gray }
        }
        Write-Detail "完整报告：$($Config.ReportPath)"
        $report | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $Config.ReportPath -Encoding UTF8
        return 1
    }

    Write-Ok ("检查通过：{0}，识别到 {1} 个技能（{2}）" -f $check.status, @($check.skills).Count, (@($check.skills) -join ', '))
    if ($check.stats) {
        Write-Detail ("压缩包 {0:N1} KiB / 解压 {1:N1} KiB / 条目 {2}" -f ($check.stats.archive_bytes / 1KB), ($check.stats.verified_uncompressed_bytes / 1KB), $check.stats.entry_count)
    }

    if ($SaveCookie -and $Cookie -and $Cookie.Trim().Length -gt 0) {
        $dir = Split-Path -Parent $CookieFile
        if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
        Set-Content -LiteralPath $CookieFile -Value $Cookie.Trim() -Encoding UTF8 -NoNewline
        Write-Ok "Cookie 已保存到 $CookieFile"
    }

    $report | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $Config.ReportPath -Encoding UTF8

    if ($Config.NoUpload) {
        Write-Step "4/4 跳过上传（-NoUpload）"
        Write-Ok "可上传包：$candidate"
        return 0
    }

    Write-Step "4/4 上传到测试环境"
    $cookieValue = Get-CookieValue -Inline $Config.Cookie -File $Config.CookieFile
    if (-not $cookieValue) {
        Write-Err "缺少登录 Cookie，无法自动上传。"
        Write-Detail "获取方式：在已登录的浏览器里 F12 → Network → 任一 copilot-api.wps.cn 请求 → 复制 Request Headers 的 cookie 整行。"
        Write-Detail "首次保存：  .\publish.ps1 -SaveCookie -Cookie `"<粘贴 cookie>`""
        Write-Detail "或设置环境变量 LINGXI_COOKIE，或写入文件：$($Config.CookieFile)"
        Write-Detail "只想先拿到合规包：加 -NoUpload"
        return 3
    }

    $uploader = Join-Path $PSScriptRoot 'upload.mjs'
    if (-not (Test-Path -LiteralPath $uploader)) {
        Write-Err "缺少上传脚本：$uploader"
        return 2
    }
    if (-not $Config.NodeExe) {
        Write-Err "找不到 Node 运行时（上传需要）。用 -NodeExe 指定 node.exe。"
        return 2
    }

    $previousCookie = $env:LINGXI_COOKIE
    $env:LINGXI_COOKIE = $cookieValue
    try {
        $uploadArgs = @($uploader, '--file', $candidate, '--endpoint', $Config.Endpoint)
        $uploadResult = Invoke-NativeJson -Exe $Config.NodeExe -Arguments $uploadArgs
    } finally {
        $env:LINGXI_COOKIE = $previousCookie
    }

    if ($uploadResult.Json) {
        $report.upload = [ordered]@{
            ok     = [bool]$uploadResult.Json.ok
            status = $uploadResult.Json.status
            body   = [string]$uploadResult.Json.body
        }
        if ($uploadResult.Json.ok) {
            Write-Ok ("上传成功：HTTP {0}" -f $uploadResult.Json.status)
            $bodyText = [string]$uploadResult.Json.body
            if ($bodyText) { Write-Detail $bodyText.Substring(0, [Math]::Min(400, $bodyText.Length)) }
            $report | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $Config.ReportPath -Encoding UTF8
            return 0
        }
        Write-Err ("上传失败：HTTP {0}" -f $uploadResult.Json.status)
        $bodyText = [string]$uploadResult.Json.body
        if ($bodyText) { Write-Detail $bodyText.Substring(0, [Math]::Min(800, $bodyText.Length)) }
        if ([int]$uploadResult.Json.status -eq 401 -or [int]$uploadResult.Json.status -eq 403) {
            Write-Detail "登录态无效或过期，重新复制 cookie 后执行 .\publish.ps1 -SaveCookie -Cookie `"<cookie>`""
        }
    } else {
        Write-Err "上传脚本未返回可解析 JSON（exit=$($uploadResult.ExitCode)）。"
        if ($uploadResult.StdErr) { Write-Detail $uploadResult.StdErr.Trim() }
        if ($uploadResult.StdOut) { Write-Detail $uploadResult.StdOut.Trim() }
    }

    $report | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $Config.ReportPath -Encoding UTF8
    return 3
}

# ---------- 主流程 ----------

if (-not $SkillsDir) {
    $SkillsDir = Join-Path $HOME 'Desktop\skill_zip_check_1.0.0\bin\skills'
}
if (-not (Test-Path -LiteralPath $SkillsDir)) {
    Write-Err "找不到 skills 目录：$SkillsDir（用 -SkillsDir 指定）"
    exit 2
}
$SkillsDir = (Resolve-Path -LiteralPath $SkillsDir).Path
if (-not $BinDir) {
    # 优先使用技能自带的 bin\（skill-zip-fix / skill-zip-check 随技能分发），
    # 其次依次回退：skills 上级目录、Desktop / Downloads 的 skill_zip_check_1.0.0\bin
    $binCandidates = @(
        (Join-Path $PSScriptRoot '..\bin'),
        (Split-Path -Parent $SkillsDir),
        (Join-Path $HOME 'Desktop\skill_zip_check_1.0.0\bin'),
        (Join-Path $HOME 'Downloads\skill_zip_check_1.0.0\bin')
    )
    foreach ($c in $binCandidates) {
        if ($c -and
            (Test-Path -LiteralPath (Join-Path $c 'skill-zip-check-windows-amd64.exe')) -and
            (Test-Path -LiteralPath (Join-Path $c 'skill-zip-fix-windows-amd64.exe'))) {
            $BinDir = $c
            break
        }
    }
}
if (-not $BinDir) { $BinDir = Split-Path -Parent $SkillsDir }
if (-not (Test-Path -LiteralPath $BinDir)) { $BinDir = (New-Item -ItemType Directory -Force -Path $BinDir).FullName } else { $BinDir = (Resolve-Path -LiteralPath $BinDir).Path }
if (-not $OutDir) { $OutDir = $BinDir }
if (-not (Test-Path -LiteralPath $OutDir)) { New-Item -ItemType Directory -Force -Path $OutDir | Out-Null }
if (-not $CookieFile) { $CookieFile = Join-Path $HOME '.dsh\secrets\lingxi-cookie.txt' }

$config = @{
    SkillsDir   = $SkillsDir
    BinDir      = $BinDir
    OutDir      = $OutDir
    ZipName     = 'skills.zip'
    FixedZipName = 'skills.utf8-fixed.zip'
    Endpoint    = $Endpoint
    Cookie      = $Cookie
    CookieFile  = $CookieFile
    NoUpload    = [bool]$NoUpload
    MaxDiagnostics = $MaxDiagnostics
    NodeExe     = (Resolve-NodeExe -Explicit $NodeExe)
    ReportPath  = (Join-Path $OutDir 'publish-last.json')
}

Write-Host ""
Write-Host "skill-zip-publish  |  $($config.SkillsDir)" -ForegroundColor White

if (-not $Watch) {
    exit (Invoke-PublishOnce -Config $config)
}

Write-Host "监视模式：改动 $($config.SkillsDir) 后自动重跑（Ctrl+C 退出）" -ForegroundColor Yellow
$lastHash = Get-TreeSnapshot -Root $config.SkillsDir
$code = Invoke-PublishOnce -Config $config
Write-Host ""
Write-Host "[watch] 等待改动…（上次退出码 $code）" -ForegroundColor Yellow

while ($true) {
    Start-Sleep -Milliseconds 1500
    $hash = Get-TreeSnapshot -Root $config.SkillsDir
    if ($hash -eq $lastHash) { continue }

    # 等改动稳定后再跑，避免半保存状态
    $stableSince = Get-Date
    while (((Get-Date) - $stableSince).TotalSeconds -lt $QuietSeconds) {
        Start-Sleep -Milliseconds 700
        $again = Get-TreeSnapshot -Root $config.SkillsDir
        if ($again -ne $hash) {
            $hash = $again
            $stableSince = Get-Date
        }
    }
    $lastHash = $hash

    Write-Host ""
    Write-Host "[watch] 检测到改动，开始发布 $(Get-Date -Format 'HH:mm:ss')" -ForegroundColor Yellow
    $code = Invoke-PublishOnce -Config $config
    Write-Host ""
    Write-Host "[watch] 等待改动…（上次退出码 $code）" -ForegroundColor Yellow
}
