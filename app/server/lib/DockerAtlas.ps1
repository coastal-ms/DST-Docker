function Get-DuneDockerAtlasSession {
    # This file is published atomically by the CPU-limited Atlas service.
    # Never return the private loopback URL or session key to the browser.
    $root='/data/state/DuneServer/atlas'
    try {
        $endpoint="$root/docker-ready.json"
        $preference="$root/settings/live-v1.json"
        $stamp=[IO.File]::GetLastWriteTimeUtc($endpoint).Ticks
        $saved=[IO.File]::GetLastWriteTimeUtc($preference).Ticks
        $cache=Get-Variable -Name DuneAtlasSessionCache -Scope Script -ValueOnly -ErrorAction SilentlyContinue
        if ($cache -and $cache.stamp -eq $stamp -and $cache.saved -eq $saved) { return $cache.session }
        $record=[IO.File]::ReadAllText($endpoint) | ConvertFrom-Json -ErrorAction Stop
        $url=ConvertTo-DuneAtlasSessionUrl $record.url
        if ($url) {
            $disabled=$false
            if ([IO.File]::Exists($preference)) {
                try {
                    $disabled=([IO.File]::ReadAllText($preference) | ConvertFrom-Json -AsHashtable -ErrorAction Stop)['mapsDisabled'] -eq $true
                } catch { $disabled=$false }
            }
            $session=@{available=$true;url=$url;mode='snapshot';hosting='docker';mapsDisabled=$disabled}
            $script:DuneAtlasSessionCache=@{stamp=$stamp;saved=$saved;session=$session}
            return $session
        }
    } catch { }
    return @{available=$false;reasonCode='startup-pending'}
}
