<#
.SYNOPSIS
VS Code with the Claude Code extension, as a learner has it, on a hidden Windows desktop.

.DESCRIPTION
start   Starts VS Code on the hidden desktop "megalinter-e2e" (never shown on the user's screen), on -Folder,
        with remote debugging on -Port for drive.mjs. Learner profile: its own user data and extensions
        folders, and its own Claude Code configuration (CLAUDE_CONFIG_DIR) holding only the MegaLinter plugin.
        Stops a running e2e instance first, and forgets its open tabs unless -KeepState.
stop    Stops the e2e VS Code: only the processes whose command line holds the e2e user data folder.
signin  Starts the e2e VS Code VISIBLE with a Claude Code tab, for the one-time sign-in by the user, and
        installs the MegaLinter plugin in the learner Claude configuration when missing.
status  Shows the profile, the sign-in, the plugin and the running instance.

.EXAMPLE
powershell -File vscode.ps1 start -Folder C:\tmp\megalinter-training
powershell -File vscode.ps1 stop
#>
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSReviewUnusedParameter', '', Justification = 'Read by the functions of this script')]
[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [ValidateSet('start', 'stop', 'signin', 'status')]
    [string]$Action = 'status',
    [string]$Folder = (Get-Location).Path,
    [int]$Port = 9224,
    [string]$UserData = (Join-Path $env:LOCALAPPDATA 'megalinter-e2e-vscode'),
    [string]$Extensions = (Join-Path $env:LOCALAPPDATA 'megalinter-e2e-vscode-ext'),
    [string]$ClaudeConfig = (Join-Path $env:LOCALAPPDATA 'megalinter-e2e-claude'),
    [string]$Desktop = 'megalinter-e2e',
    # Model of the learner agent: an alias (sonnet, opus) or a model id. Default: $env:E2E_AGENT_MODEL, else sonnet
    [string]$Model = $(if ($env:E2E_AGENT_MODEL) { $env:E2E_AGENT_MODEL } else { 'sonnet' }),
    # Branch of oxsecurity/megalinter the MegaLinter plugin comes from: empty = main, as a learner installs it.
    # The branch under test when its skills changed. Default: $env:E2E_PLUGIN_REF
    [string]$PluginRef = $env:E2E_PLUGIN_REF,
    [switch]$KeepState,
    [switch]$NoPluginUpdate
)
$ErrorActionPreference = 'Stop'

# The extensions a learner of the course has: Claude Code, and YAML for .mega-linter.yml
$LearnerExtensions = @('anthropic.claude-code', 'redhat.vscode-yaml')

# Clean screenshots: light theme, no AI features of VS Code itself, no welcome page, tips, minimap or updates
$Settings = [ordered]@{
    'chat.disableAIFeatures'                       = $true
    'workbench.startupEditor'                      = 'none'
    'workbench.colorTheme'                         = 'Light Modern'
    'workbench.secondarySideBar.defaultVisibility' = 'hidden'
    'workbench.tips.enabled'                       = $false
    'window.commandCenter'                         = $false
    'window.restoreWindows'                        = 'none'
    'window.dialogStyle'                           = 'custom'
    'window.zoomLevel'                             = 0
    'editor.minimap.enabled'                       = $false
    'editor.occurrencesHighlight'                  = 'off'
    'editor.selectionHighlight'                    = $false
    'editor.fontSize'                              = 14
    'telemetry.telemetryLevel'                     = 'off'
    'update.mode'                                  = 'none'
    'extensions.autoUpdate'                        = $false
    'extensions.ignoreRecommendations'             = $true
    'git.openRepositoryInParentFolders'            = 'never'
    'security.workspace.trust.enabled'             = $false
    'claudeCode.preferredLocation'                 = 'panel'
    'claudeCode.hideOnboarding'                    = $true
    'claudeCode.promptSuggestions'                 = $false
}

function Get-CodeExe {
    $candidates = @(
        (Join-Path $env:LOCALAPPDATA 'Programs\Microsoft VS Code\Code.exe'),
        (Join-Path $env:ProgramFiles 'Microsoft VS Code\Code.exe')
    )
    $cli = Get-Command code.cmd -ErrorAction SilentlyContinue
    if ($cli) {
        $candidates += Join-Path (Split-Path (Split-Path $cli.Source)) 'Code.exe'
    }
    foreach ($candidate in $candidates) {
        if (Test-Path $candidate) {
            return $candidate
        }
    }
    throw 'VS Code is not installed (Code.exe not found)'
}

function Get-E2eProcess {
    # Only the processes started with the e2e user data folder: never the user's own VS Code
    $pattern = '--user-data-dir="?' + [regex]::Escape($UserData) + '"?(\s|$)'
    $all = @(Get-CimInstance Win32_Process -Filter "Name='Code.exe'" | Where-Object { $_.CommandLine -match $pattern })
    $ids = $all | ForEach-Object { $_.ProcessId }
    return @($all | Where-Object { $ids -notcontains $_.ParentProcessId })
}

function Invoke-Stop {
    $roots = Get-E2eProcess
    foreach ($root in $roots) {
        # /T: the renderers, the extension host and the claude processes it started go with it
        & taskkill.exe /T /F /PID $root.ProcessId | Out-Null
    }
    for ($i = 0; $i -lt 50 -and @(Get-E2eProcess).Count -gt 0; $i++) {
        Start-Sleep -Milliseconds 200
    }
    Write-Output "e2e VS Code stopped ($(@($roots).Count) instance(s))"
}

function Initialize-Profile {
    New-Item -ItemType Directory -Force (Join-Path $UserData 'User') | Out-Null
    [IO.File]::WriteAllText((Join-Path $UserData 'User\settings.json'), ($Settings | ConvertTo-Json))
    New-Item -ItemType Directory -Force $Extensions | Out-Null
    $source = Join-Path $env:USERPROFILE '.vscode\extensions'
    foreach ($id in $LearnerExtensions) {
        if (Get-ChildItem $Extensions -Directory -Filter "$id-*" -ErrorAction SilentlyContinue) {
            continue
        }
        $found = Get-ChildItem $source -Directory -Filter "$id-*" -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1
        if (-not $found) {
            throw "Extension $id is not installed in $($source): install it in your VS Code first"
        }
        Copy-Item -Recurse $found.FullName (Join-Path $Extensions $found.Name)
        # VS Code rebuilds its list of the extensions folder when the list is missing
        Remove-Item -Force (Join-Path $Extensions 'extensions.json') -ErrorAction SilentlyContinue
        Write-Output "copied extension $($found.Name)"
    }
    if (-not $KeepState) {
        # Restored tabs of an earlier run (stale Claude Code panels) and a broken webview service worker
        # cache ("Could not register service worker") are both forgotten
        foreach ($folder in @('User\workspaceStorage', 'Backups', 'Service Worker', 'Cache', 'Code Cache', 'GPUCache')) {
            Remove-Item -Recurse -Force (Join-Path $UserData $folder) -ErrorAction SilentlyContinue
        }
    }
}

function Write-LearnerModel {
    # The model of every new Claude Code session of the learner configuration (settings.json "model")
    $path = Join-Path $ClaudeConfig 'settings.json'
    $json = if (Test-Path $path) { Get-Content -Raw $path | ConvertFrom-Json } else { New-Object PSObject }
    $json | Add-Member -NotePropertyName 'model' -NotePropertyValue $Model -Force
    # No attribution line in the commits and pull requests of the learner's agent
    $json | Add-Member -NotePropertyName 'attribution' -NotePropertyValue ([PSCustomObject]@{ commit = ''; pr = '' }) -Force
    # The npm configuration of the maintainer without its credentials: a command such as "npm config" prints them
    $npmrc = Join-Path $ClaudeConfig 'npmrc'
    $source = Join-Path $env:USERPROFILE '.npmrc'
    $lines = if (Test-Path $source) { @(Get-Content $source | Where-Object { $_ -notmatch '^\s*//|_auth|_password|username|email|token' }) } else { @() }
    [IO.File]::WriteAllLines($npmrc, [string[]]$lines)
    if (-not $json.PSObject.Properties['env']) {
        $json | Add-Member -NotePropertyName 'env' -NotePropertyValue (New-Object PSObject)
    }
    $json.env | Add-Member -NotePropertyName 'NPM_CONFIG_USERCONFIG' -NotePropertyValue ($npmrc -replace '\\', '/') -Force
    # No container engine answers: the runner starts docker itself, which the rules below do not see
    $json.env | Add-Member -NotePropertyName 'DOCKER_HOST' -NotePropertyValue 'tcp://127.0.0.1:1' -Force
    $json.env | Add-Member -NotePropertyName 'CONTAINER_HOST' -NotePropertyValue 'tcp://127.0.0.1:1' -Force
    # The same refusals as agent-run.sh: no container, and no repository approved or trusted by the agent
    $rules = @('docker:*', 'docker-compose:*', 'podman:*', '*--trust-repo-commands*', '*--approve-repo*', '*--always-approve-repo*',
        '*NATIVE_TRUST_REPO_COMMANDS*', '*NATIVE_REPO_APPROVED*', '*approved-repositories.json*', 'git *--no-verify*')
    $deny = @(foreach ($tool in @('Bash', 'PowerShell')) { foreach ($rule in $rules) { "$tool($rule)" } })
    $json | Add-Member -NotePropertyName 'permissions' -NotePropertyValue ([PSCustomObject]@{ deny = $deny }) -Force
    [IO.File]::WriteAllText($path, ($json | ConvertTo-Json -Depth 20))
    Write-Output "learner model: $Model"
}

function Initialize-LearnerEnvironment {
    # The maintainer's session must not leak into the learner's agent: the calling agent's own variables,
    # the user's VS Code terminal (its git askpass would answer from the user's window), API keys that
    # would replace the learner's sign-in, MegaLinter native mode home, a global mega-linter-runner
    Get-ChildItem Env: | Where-Object { $_.Name -match '^(CLAUDE|ANTHROPIC_|VSCODE_|ELECTRON_|TERM_PROGRAM)|^MEGALINTER_HOME$' } | ForEach-Object {
        [Environment]::SetEnvironmentVariable($_.Name, $null)
    }
    $env:CLAUDE_CONFIG_DIR = $ClaudeConfig
    # The agent's Bash tool rebuilds PATH from the login shell, which brings a global mega-linter-runner back:
    # learner-env.sh, sourced before each command, drops it again
    $env:CLAUDE_ENV_FILE = (Resolve-Path (Join-Path $PSScriptRoot '..\learner-env.sh')).Path
    $kept = $env:PATH -split ';' | Where-Object { $_ -and -not ((Test-Path (Join-Path $_ 'mega-linter-runner')) -or (Test-Path (Join-Path $_ 'mega-linter-runner.cmd'))) }
    $env:PATH = $kept -join ';'
}

function Get-CodeArgument {
    param([string]$Target)
    return "--remote-debugging-port=$Port --user-data-dir=`"$UserData`" --extensions-dir=`"$Extensions`" --new-window --skip-welcome --skip-release-notes --disable-workspace-trust `"$Target`""
}

function Wait-DebugPort {
    for ($i = 0; $i -lt 60; $i++) {
        try {
            Invoke-RestMethod -TimeoutSec 2 "http://127.0.0.1:$Port/json/version" | Out-Null
            return
        }
        catch {
            Start-Sleep -Milliseconds 500
        }
    }
    throw "VS Code did not open its debugging port $Port"
}

function Test-PortFree {
    $listener = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue
    return -not $listener
}

function Sync-LearnerPlugin {
    param([switch]$InstallOnly)
    $claude = Get-Command claude -ErrorAction SilentlyContinue
    if (-not $claude) {
        Write-Output 'WARN claude CLI not found: the MegaLinter plugin of the learner configuration is not checked'
        return
    }
    # claude plugin also edits the project settings of the current folder (enabledPlugins and
    # extraKnownMarketplaces of .claude/settings.json): run it where there are none
    $null = New-Item -ItemType Directory -Force $ClaudeConfig
    Push-Location $ClaudeConfig
    try {
        $installed = Join-Path $ClaudeConfig 'plugins\installed_plugins.json'
        $present = (Test-Path $installed) -and ((Get-Content -Raw $installed) -match 'megalinter@megalinter')
        # The marketplace follows -PluginRef: a marketplace of another ref is removed and added again
        $known = Join-Path $ClaudeConfig 'plugins\known_marketplaces.json'
        $currentRef = if (Test-Path $known) { (Get-Content -Raw $known | ConvertFrom-Json).megalinter.source.ref } else { $null }
        if ($present -and ("$currentRef" -ne "$PluginRef")) {
            & $claude.Source plugin uninstall megalinter@megalinter | Out-Null
            & $claude.Source plugin marketplace remove megalinter | Out-Null
            $present = $false
        }
        if (-not $present) {
            $source = if ($PluginRef) { "oxsecurity/megalinter#$PluginRef" } else { 'oxsecurity/megalinter' }
            & $claude.Source plugin marketplace add $source
            & $claude.Source plugin install megalinter@megalinter
        }
        elseif (-not $InstallOnly) {
            # A learner installs the plugin on the day: the walk uses the latest one
            # plugin update keeps the cached copy while the version number is unchanged, which is the case of every
            # commit of a branch: install it again to get the skills of the branch head
            & $claude.Source plugin marketplace update megalinter | Out-Null
            & $claude.Source plugin uninstall megalinter@megalinter | Out-Null
            & $claude.Source plugin install megalinter@megalinter | Out-Null
        }
    }
    finally {
        Pop-Location
    }
}

$HiddenDesktopSource = @'
using System;
using System.Runtime.InteropServices;
public static class MegaLinterE2eDesktop {
    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    public struct STARTUPINFO {
        public int cb; public string lpReserved; public string lpDesktop; public string lpTitle;
        public int dwX; public int dwY; public int dwXSize; public int dwYSize; public int dwXCountChars;
        public int dwYCountChars; public int dwFillAttribute; public int dwFlags; public short wShowWindow;
        public short cbReserved2; public IntPtr lpReserved2; public IntPtr hStdInput; public IntPtr hStdOutput; public IntPtr hStdError;
    }
    [StructLayout(LayoutKind.Sequential)]
    public struct PROCESS_INFORMATION { public IntPtr hProcess; public IntPtr hThread; public int dwProcessId; public int dwThreadId; }
    [DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    public static extern IntPtr CreateDesktop(string name, IntPtr device, IntPtr devmode, int flags, uint access, IntPtr sa);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    public static extern bool CreateProcess(string app, string cmd, IntPtr pa, IntPtr ta, bool inherit, uint flags, IntPtr env, string dir, ref STARTUPINFO si, out PROCESS_INFORMATION pi);
    // A desktop that is never switched to: windows created on it are never shown on the user's screen
    public static int Start(string desktop, string app, string cmd) {
        IntPtr h = CreateDesktop(desktop, IntPtr.Zero, IntPtr.Zero, 0, 0x10000000, IntPtr.Zero);
        if (h == IntPtr.Zero) throw new Exception("CreateDesktop failed " + Marshal.GetLastWin32Error());
        STARTUPINFO si = new STARTUPINFO(); si.cb = Marshal.SizeOf(si); si.lpDesktop = desktop;
        PROCESS_INFORMATION pi;
        if (!CreateProcess(app, cmd, IntPtr.Zero, IntPtr.Zero, false, 0, IntPtr.Zero, null, ref si, out pi))
            throw new Exception("CreateProcess failed " + Marshal.GetLastWin32Error());
        return pi.dwProcessId;
    }
}
'@

switch ($Action) {
    'status' {
        $code = try { Get-CodeExe } catch { 'MISSING' }
        Write-Output "VS Code:            $code"
        foreach ($id in $LearnerExtensions) {
            $ext = Get-ChildItem $Extensions -Directory -Filter "$id-*" -ErrorAction SilentlyContinue | Select-Object -First 1
            Write-Output ("extension {0,-20} {1}" -f $id, $(if ($ext) { $ext.Name } else { 'MISSING' }))
        }
        Write-Output "signed in:          $(Test-Path (Join-Path $ClaudeConfig '.credentials.json'))"
        $learnerSettings = Join-Path $ClaudeConfig 'settings.json'
        $learnerModel = if (Test-Path $learnerSettings) { (Get-Content -Raw $learnerSettings | ConvertFrom-Json).model } else { $null }
        Write-Output "learner model:      $(if ($learnerModel) { $learnerModel } else { 'default' }) (start sets $Model)"
        $plugins = Join-Path $ClaudeConfig 'plugins\installed_plugins.json'
        Write-Output "MegaLinter plugin:  $((Test-Path $plugins) -and ((Get-Content -Raw $plugins) -match 'megalinter@megalinter'))"
        $known = Join-Path $ClaudeConfig 'plugins\known_marketplaces.json'
        $ref = if (Test-Path $known) { (Get-Content -Raw $known | ConvertFrom-Json).megalinter.source.ref } else { $null }
        Write-Output "plugin branch:      $(if ($ref) { $ref } else { 'main' })"
        Write-Output "running instances:  $(@(Get-E2eProcess).Count)"
        Write-Output "port $Port free:     $(Test-PortFree)"
    }
    'stop' {
        Invoke-Stop
    }
    'start' {
        $code = Get-CodeExe
        $target = (Resolve-Path $Folder).Path
        if (-not (Test-Path (Join-Path $ClaudeConfig '.credentials.json'))) {
            throw "The learner Claude configuration $ClaudeConfig is not signed in: run 'vscode.ps1 signin' once"
        }
        if (@(Get-E2eProcess).Count -gt 0) {
            Invoke-Stop
        }
        if (-not (Test-PortFree)) {
            throw "Port $Port is used by another program: pass -Port"
        }
        Initialize-Profile
        Write-LearnerModel
        # Sets CLAUDE_CONFIG_DIR: the plugin commands below must act on the learner's configuration, never the maintainer's
        Initialize-LearnerEnvironment
        if (-not $NoPluginUpdate) {
            Sync-LearnerPlugin
        }
        Add-Type -TypeDefinition $HiddenDesktopSource
        $processId = [MegaLinterE2eDesktop]::Start($Desktop, $code, "`"$code`" $(Get-CodeArgument $target)")
        Wait-DebugPort
        Write-Output "VS Code started on the hidden desktop $Desktop, pid $processId, debugging port $Port, folder $target"
    }
    'signin' {
        $code = Get-CodeExe
        if (@(Get-E2eProcess).Count -gt 0) {
            # Same user data folder = same VS Code instance: the window would open on the hidden desktop
            Invoke-Stop
        }
        Initialize-Profile
        Initialize-LearnerEnvironment
        Sync-LearnerPlugin -InstallOnly
        $target = (Resolve-Path $Folder).Path
        Start-Process -FilePath $code -ArgumentList (Get-CodeArgument $target)
        Wait-DebugPort
        & node (Join-Path $PSScriptRoot 'drive.mjs') --port $Port panel
        Write-Output 'Sign in to Claude Code in the VS Code window that opened, then close it.'
        Write-Output "Signed in when $ClaudeConfig\.credentials.json exists."
    }
}
