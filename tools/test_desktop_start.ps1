# Run from PowerShell 7 on an interactive Windows desktop. Only touch our temporary profile.
param([Parameter(Mandatory)][string]$Exe)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -Name StudioTest -Namespace Win32 -MemberDefinition @'
    [System.Runtime.InteropServices.DllImport("user32.dll")]
    public static extern bool PostMessageW(IntPtr hWnd, uint msg, IntPtr wParam, IntPtr lParam);
'@
$program=(Resolve-Path -LiteralPath $Exe).Path
$root=Split-Path $program
$version=(Get-Content -LiteralPath "$root\VERSION.txt" -Raw).Trim()
$local=Join-Path ([IO.Path]::GetTempPath()) ("livery-launch-"+[guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $local | Out-Null
$privateProfile=Join-Path $local 'LiveryStudio\webview_app_profile'
$testEnv=@{LOCALAPPDATA=$local; APPDATA=$local; WT_LIVERY_STUDIO_SETTINGS="$local\settings.json"; LIVERY_STUDIO_SESSION_DIR="$local\sessions"}
function Start-StudioTest([string]$name) {
    Start-Process -FilePath $program -WorkingDirectory $root -Environment $testEnv -WindowStyle Hidden -RedirectStandardOutput "$local\$name.out" -RedirectStandardError "$local\$name.err" -PassThru
}
function Get-StudioTestWindow {
    $browser=Get-CimInstance Win32_Process -Filter "Name='msedge.exe' OR Name='chrome.exe'" | Where-Object {
        $_.CommandLine -and $_.CommandLine.Contains($privateProfile) -and $_.CommandLine.Contains('--app=http://127.0.0.1:') -and $_.CommandLine -notlike '*--type=*'
    }
    # An Edge process may also own windows other than the studio.
    foreach ($b in $browser) {
        $condition=[System.Windows.Automation.PropertyCondition]::new(
            [System.Windows.Automation.AutomationElement]::ProcessIdProperty, [int]$b.ProcessId)
        $windows=[System.Windows.Automation.AutomationElement]::RootElement.FindAll(
            [System.Windows.Automation.TreeScope]::Children, $condition)
        foreach ($window in $windows) {
            if ($window.Current.Name -match '(战争雷霆智能涂装工作台|War Thunder Livery Studio)' -and
                    $window.Current.Name.Contains($version)) { return $window }
        }
    }
}
function Wait-StudioTestWindow([string]$name) {
    for ($i=0;$i -lt 100;$i++){
        $browser=Get-StudioTestWindow
        if ($browser) {break}
        Start-Sleep -Milliseconds 150
    }
    if (!$browser) {throw "Missing title in $name"}
    $url=[regex]::Match((Get-Content "$local\$name.out" -Raw),'http://127\.0\.0\.1:\d+').Value
    if (!$url -or (Invoke-RestMethod "$url/api/health" -NoProxy -TimeoutSec 3).version -ne $version) {throw "No healthy engine in $name"}
    "PASS $name $url $($browser.Current.Name) PID=$($browser.Current.ProcessId) HWND=$($browser.Current.NativeWindowHandle)"
}
function Close-StudioTestWindow {
    $browser=Get-StudioTestWindow
    if ($browser) {
        $hwnd=$browser.Current.NativeWindowHandle
        if (!$hwnd -or ![Win32.StudioTest]::PostMessageW($hwnd, 0x10, 0, 0)) {throw 'Could not request WM_CLOSE'}
    }
}
"isolated results $local"
try {
    $owner=Start-StudioTest 'first'
    Wait-StudioTestWindow 'first'
    $second=Start-StudioTest 'repeat'
    if (!$second.WaitForExit(10000) -or $second.ExitCode -ne 0) {throw 'Second launcher did not reuse the running session'}
    if ((Get-Content "$local\repeat.out" -Raw) -match 'LIVERY_ENGINE_READY') {throw 'Duplicate engine opened another port'}
    Wait-StudioTestWindow 'first'
    if ($owner.HasExited) {throw 'Original engine disappeared'}
    'PASS repeated launch kept the original window and port'
    Close-StudioTestWindow
    if (!$owner.WaitForExit(15000) -or $owner.ExitCode -ne 0) {throw 'Window close did not stop the owner'}
    $again=Start-StudioTest 'restart'
    Wait-StudioTestWindow 'restart'
    Close-StudioTestWindow
    if (!$again.WaitForExit(15000) -or $again.ExitCode -ne 0) {throw 'Restart did not shut down normally'}
    'PASS close and immediate restart'
    $race=@(Start-StudioTest 'race0'; Start-StudioTest 'race1')
    for ($i=0;$i -lt 160 -and !$race[0].HasExited -and !$race[1].HasExited;$i++) {
        Start-Sleep -Milliseconds 100
    }
    $winner=if ($race[0].HasExited) {1} else {0}
    $other=1-$winner
    if (!$race[$other].HasExited -or $race[$other].ExitCode -ne 0 -or
        (Get-Content "$local\race$other.out" -Raw) -match 'LIVERY_ENGINE_READY') {throw 'Concurrent launch started a second engine'}
    Wait-StudioTestWindow "race$winner"
    Close-StudioTestWindow
    if (!$race[$winner].WaitForExit(15000) -or $race[$winner].ExitCode -ne 0) {throw 'Concurrent owner did not close'}
    'PASS simultaneous cold launch, exactly one server'
} finally {
    for($i=0;$i -lt 3 -and (Get-StudioTestWindow);$i++){Close-StudioTestWindow;Start-Sleep -Milliseconds 1200}
}
