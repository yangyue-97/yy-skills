<#
.SYNOPSIS
    Extract CodeView debug info from a PE (DLL/EXE) and download matching PDB from a symbol server.
.PARAMETER DllPath
    Path to the PE file.
.PARAMETER SymbolServer
    Symbol server URL (Microsoft symsrv protocol).
.PARAMETER OutputDir
    Directory to save the downloaded PDB.
#>
param(
    [Parameter(Mandatory)][string]$DllPath,
    [string]$SymbolServer = "http://127.0.0.1:8001",
    [string]$OutputDir = "."
)

$ErrorActionPreference = "Stop"

function Get-PdbDebugInfo {
    param([string]$Path)

    $stream = [System.IO.File]::OpenRead($Path)
    $reader = New-Object System.IO.BinaryReader($stream)
    try {
        # DOS header → PE offset
        $stream.Position = 0x3C
        $peOffset = $reader.ReadInt32()

        # PE signature
        $stream.Position = $peOffset
        if ($reader.ReadInt32() -ne 0x00004550) { throw "Not a valid PE file" }

        # COFF header
        $machine           = $reader.ReadUInt16()
        $numberOfSections  = $reader.ReadUInt16()
        $reader.ReadBytes(12) | Out-Null          # skip TimeDateStamp … NumberOfSymbols
        $sizeOfOptionalHeader = $reader.ReadUInt16()
        $reader.ReadUInt16() | Out-Null            # Characteristics

        # Optional header magic → locate debug data directory (index 6)
        $optStart = $stream.Position
        $magic    = $reader.ReadUInt16()
        $ddBase   = if ($magic -eq 0x20B) { 112 } else { 96 }   # PE32+ vs PE32
        $stream.Position = $optStart + $ddBase + 6 * 8
        $debugRva  = $reader.ReadUInt32()
        $debugSize = $reader.ReadUInt32()
        if ($debugRva -eq 0) { throw "PE has no debug directory" }

        # Section table → RVA-to-file-offset mapping
        $stream.Position = $optStart + $sizeOfOptionalHeader
        $sections = @()
        for ($i = 0; $i -lt $numberOfSections; $i++) {
            $reader.ReadBytes(8) | Out-Null   # Name
            $vs  = $reader.ReadUInt32()       # VirtualSize
            $va  = $reader.ReadUInt32()       # VirtualAddress
            $srd = $reader.ReadUInt32()       # SizeOfRawData
            $prd = $reader.ReadUInt32()       # PointerToRawData
            $reader.ReadBytes(16) | Out-Null  # remaining fields
            $sections += @{ VA = $va; SRD = $srd; PRD = $prd }
        }

        function Convert-RvaToOffset([uint32]$rva) {
            foreach ($s in $sections) {
                if ($rva -ge $s.VA -and $rva -lt ($s.VA + $s.SRD)) {
                    return $rva - $s.VA + $s.PRD
                }
            }
            throw "Cannot map RVA 0x$($rva.ToString('X')) to file offset"
        }

        # Walk debug directory entries (28 bytes each)
        $debugFileOff = Convert-RvaToOffset $debugRva
        $entryCount   = [math]::Floor($debugSize / 28)
        for ($i = 0; $i -lt $entryCount; $i++) {
            $stream.Position = $debugFileOff + $i * 28
            $reader.ReadBytes(12) | Out-Null   # Characteristics, TimeDateStamp, Versions
            $type = $reader.ReadUInt32()        # Type
            $reader.ReadUInt32() | Out-Null     # SizeOfData
            $reader.ReadUInt32() | Out-Null     # AddressOfRawData
            $ptrRaw = $reader.ReadUInt32()      # PointerToRawData

            if ($type -ne 2) { continue }       # 2 = IMAGE_DEBUG_TYPE_CODEVIEW

            $stream.Position = $ptrRaw
            $sig = [System.Text.Encoding]::ASCII.GetString($reader.ReadBytes(4))
            if ($sig -ne "RSDS") { continue }

            $guidBytes = $reader.ReadBytes(16)
            $guid = New-Object System.Guid(, $guidBytes)
            $age  = $reader.ReadUInt32()

            $pdbPathBytes = New-Object System.Collections.Generic.List[byte]
            while ($true) {
                $b = $reader.ReadByte()
                if ($b -eq 0) { break }
                $pdbPathBytes.Add($b)
            }
            $pdbFileName = [System.IO.Path]::GetFileName(
                [System.Text.Encoding]::UTF8.GetString($pdbPathBytes.ToArray()))

            return @{
                Guid       = $guid
                GuidHex    = $guid.ToString("N").ToUpper()
                Age        = $age
                AgeHex     = $age.ToString("x")
                PdbFileName = $pdbFileName
            }
        }
        throw "No RSDS CodeView entry found in debug directory"
    }
    finally {
        $reader.Close()
        $stream.Close()
    }
}

# --- Main ---
$info    = Get-PdbDebugInfo -Path $DllPath
$pdbName = $info.PdbFileName
$id      = "$($info.GuidHex)$($info.AgeHex)"
$url     = "$SymbolServer/$pdbName/$id/$pdbName"

if (-not (Test-Path $OutputDir)) { New-Item -ItemType Directory -Path $OutputDir -Force | Out-Null }
$outFile = Join-Path $OutputDir $pdbName

Write-Host "DLL       : $DllPath"
Write-Host "PDB       : $pdbName"
Write-Host "GUID      : $($info.Guid)"
Write-Host "Age       : $($info.Age)"
Write-Host "Server URL: $url"
Write-Host "Output    : $outFile"
Write-Host ""

Invoke-WebRequest -Uri $url -OutFile $outFile
Write-Host "OK - PDB downloaded to $outFile"
