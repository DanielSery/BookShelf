# Asks Knihovny.cz again for all library holdings older than a week and pushes them to main.
# Start it in a checkout of main. It may be stopped at any time; started again it goes on where it was.
$ErrorActionPreference = 'Stop'

$root = Split-Path $PSScriptRoot
$file = 'book-holdings.json'
$stale = 7

function Git {
    & $gitExe -c core.safecrlf=false -C $root @args
    if ($LASTEXITCODE) { throw "git $args failed." }
}

function Holdings {
    & python "$root\tools\holdings.py" @args
    if ($LASTEXITCODE) { throw "The lookup stopped. What it found is saved; start this script again to go on." }
}

function Get-FullGitPath([string]$name) {
    [IO.Path]::GetFullPath([IO.Path]::Combine($root, (Git rev-parse --git-path $name)))
}

function Assert-OnlyHoldingsChanged {
    $others = @(Git -c core.quotePath=false status --porcelain --untracked-files=no | Where-Object { $_.Substring(3) -ne $file })
    if ($others) { throw "Commit or undo these changes first, nothing was asked:`n$($others -join "`n")" }
}

# The newest main, with the later entry of each book from it and from this checkout.
function Sync-Main {
    if (Test-Path $mine) {
        # Stopped in the middle of the lines below.
        Holdings merge $mine
        Remove-Item $mine
    }
    Git fetch -q origin main
    $main = Git rev-parse FETCH_HEAD
    $base = Git merge-base HEAD $main
    if ($base -ne (Git rev-parse HEAD)) {
        $others = @(Git diff --name-only $base HEAD | Where-Object { $_ -ne $file })
        if ($others) { throw "This checkout has commits that are not on main, nothing was asked. They change:`n$($others -join "`n")" }
        # A commit of this script that did not reach main.
        Git reset -q --soft $base
        Git reset -q $file
    }
    if ($base -eq $main) { return }
    if (-not (Git status --porcelain $file)) {
        Git merge -q --ff-only $main
        return
    }
    Copy-Item "$root\$file" "$mine.part"
    Move-Item "$mine.part" $mine
    Git checkout -q HEAD $file
    Git merge -q --ff-only $main
    Holdings merge $mine
    Remove-Item $mine
}

function Publish-Holdings {
    foreach ($attempt in 1..5) {
        Sync-Main
        if (-not (Git status --porcelain $file)) { return }
        Git commit -q -m 'Refresh the library holdings' $file
        & $gitExe -C $root push -q origin HEAD:main
        if (-not $LASTEXITCODE) {
            Write-Host 'The new holdings are on main.' -ForegroundColor Green
            return
        }
        Start-Sleep 10
    }
    throw 'main did not take the holdings. They are kept here; start this script again to push them.'
}

# No other lookup may run while the checkout moves on, or its next save would bring older entries back.
function Lock-Lookup {
    $script:lock = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $port)
    try { $lock.Start() }
    catch { throw 'Another lookup is running on this computer. What this one has is kept; start it again after the other one.' }
}

$lock = $null
try {
    $gitExe = (Get-Command git -CommandType Application | Select-Object -First 1).Source
    & python -c 'import numpy'
    if ($LASTEXITCODE) { throw 'Python needs numpy. Install it with: python -m pip install --user numpy' }

    $branch = & $gitExe -C $root branch --show-current
    if ($branch -and $branch -ne 'main') { throw "$root is on the branch $branch. Start the script in a checkout of main." }
    $mine = Get-FullGitPath 'holdings-refresh.json'
    $port = [int](& python -c 'import sys; sys.path.insert(0, sys.argv[1]); import holdings; print(holdings.LOCK_PORT)' $PSScriptRoot)
    $started = (Get-Date).Date

    Lock-Lookup
    Assert-OnlyHoldingsChanged
    Sync-Main

    $due = [int](Holdings due --stale $stale)
    if ($due -eq 0) {
        Write-Host "All holdings are newer than $stale days; nothing was asked."
    }
    else {
        Write-Host "$(Holdings estimate --stale $stale). You can stop with Ctrl+C and start again later."
        while ($due) {
            # A run stopped just before may have asked a moment ago.
            Start-Sleep 30
            $lock.Stop()
            Holdings run --stale $stale --minutes 100000
            Lock-Lookup
            # Counted from the day of the start, as midnight makes other books due.
            $stale = 7 + ((Get-Date).Date - $started).Days
            $left = [int](Holdings due --stale $stale)
            if ($left -ge $due) { throw "$left books stay due after a whole run. Nothing was pushed." }
            $due = $left
        }
    }
    Publish-Holdings
}
catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
finally {
    if ($lock) { $lock.Stop() }
}
