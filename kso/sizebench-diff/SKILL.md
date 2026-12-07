---
name: sizebench-diff
description: >-
  Compare two versions of a Windows DLL/EXE using SizeBench to analyze binary size differences.
  Automatically downloads DLLs from URLs and fetches matching PDBs from a symbol server.
  Use when the user mentions SizeBench, binary size comparison, DLL diff, size regression,
  binary bloat analysis, or wants to compare base vs test builds.
---

# SizeBench Binary Diff

Automate a SizeBench before/after comparison: accept two DLLs (local paths),
fetch PDBs from a symbol server, and launch SizeBench diff.

## Workflow

```
Task Progress:
- [ ] Step 1: Parse inputs (base DLL, test DLL)
- [ ] Step 2: Prepare working directory
- [ ] Step 3: Obtain DLL files (download if URL)
- [ ] Step 4: Download PDBs from symbol server
- [ ] Step 5: Locate SizeBench executable
- [ ] Step 6: Launch SizeBench diff
```

### Step 1 – Parse inputs

Ask the user for:
- **Base (baseline)** DLL — local path
- **Test (current)** DLL — local path
- **Symbol server** — default `http://127.0.0.1:8001`

### Step 2 – Prepare working directory

Create a temporary workspace:

```powershell
$workDir = Join-Path $env:TEMP "sizebench-diff-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
New-Item -ItemType Directory -Path "$workDir\base", "$workDir\test" -Force
```

### Step 3 – Obtain DLL files

**If the input is a local file path:** copy it into `$workDir\base` or `$workDir\test`.+

**If the input is a URL:** download it.

```powershell
Invoke-WebRequest -Uri $url -OutFile "$workDir\base\target.dll"
```

> **URL normalization:** If the URL contains `#/` (frontend hash route, e.g.
> `https://fs.dig.kso.net/#/s3/bucket/…`), it may not work directly with
> `Invoke-WebRequest`. Try the original URL first; if it fails or returns HTML,
> strip the `#` and use `https://fs.dig.kso.net/s3/bucket/…` instead.

### Step 4 – Download PDBs

Use the bundled script to read the PE debug directory and fetch the matching PDB:

```powershell
$scriptDir = "<this-skill-folder>\scripts"

# Base
& "$scriptDir\download-pdb.ps1" `
    -DllPath "$workDir\base\<name>.dll" `
    -SymbolServer "http://127.0.0.1:8001" `
    -OutputDir "$workDir\base"

# Test
& "$scriptDir\download-pdb.ps1" `
    -DllPath "$workDir\test\<name>.dll" `
    -SymbolServer "http://127.0.0.1:8001" `
    -OutputDir "$workDir\test"
```

Replace `<this-skill-folder>` with the absolute path to this skill directory
(`C:\Users\yangyue\.cursor\skills\sizebench-diff`).

If the symbol server is unreachable or returns 404, report the error and the
constructed URL so the user can diagnose.

### Step 5 – Locate SizeBench

Find the SizeBench GUI executable (installed from Microsoft Store):

```powershell
$sizebench = Get-ChildItem "C:\Program Files\WindowsApps\MicrosoftCorporationII.SizeBench*" `
    -Recurse -Filter "SizeBench.GUI.exe" -ErrorAction SilentlyContinue |
    Select-Object -First 1 -ExpandProperty FullName

if (-not $sizebench) {
    Write-Error "SizeBench not found. Install from Microsoft Store: https://www.microsoft.com/store/productId/9NDF4N1WG7D6"
    return
}
```

### Step 6 – Launch SizeBench diff

```powershell
$baseDll = "$workDir\base\<name>.dll"
$basePdb = "$workDir\base\<name>.pdb"
$testDll = "$workDir\test\<name>.dll"
$testPdb = "$workDir\test\<name>.pdb"

& $sizebench $baseDll $basePdb $testDll $testPdb
```

SizeBench opens a GUI window showing the diff analysis. Report the working
directory path to the user so they can find the downloaded files.

## Notes

- SizeBench is a **GUI application** — the command line only controls what it opens on startup.
  There is no pure-CLI text output mode.
- The symbol server must follow the **standard Microsoft symsrv protocol**
  (`<server>/<filename.pdb>/<GUID><Age>/<filename.pdb>`).
- The `download-pdb.ps1` script parses the PE RSDS CodeView debug directory to extract the
  PDB signature. It works with both PE32 and PE32+ binaries.
