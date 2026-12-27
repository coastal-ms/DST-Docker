BeforeAll {
    . (Join-Path $PSScriptRoot '_TestHelpers.ps1')
    Import-DstLib 'GameConfig.ps1'
    Import-DstLib 'RetailServerSettings.ps1'
    Import-DstLib 'DockerSettings.ps1'
    function global:Invoke-DuneDockerManager {param($Request)}
}

Describe 'Per-map settings use the selected scope and established writers' {
    It 'matches memory observations to this world containers rather than a reused partition number' {
        $samples=@{available=$true;observedAt=100;containers=@(
            @{name='dst-other-game-2';component='game-2';memory=@{usedBytes=123}},
            @{name='dst-own-game-2';component='game-2';memory=@{usedBytes=456}},
            @{name='dst-own-game-2-previous-12345678';component='game-2';memory=@{usedBytes=789}}
        )}
        $result=Select-DuneDockerMapSamples -Samples $samples -Services @(@{name='dst-own-game-2';component='game-2'})
        $result.containers.Count|Should -Be 1
        $result.containers[0].memory.usedBytes|Should -Be 456
        $result.observedAt|Should -Be 100
        $samples.containers.Count|Should -Be 3
    }
    BeforeEach {
        $script:raw="; preserve`n[/Script/DuneSandbox.UserServerCustomSettings]`nDifficultyLevel=Custom`nPVPMode=Limited`nGatheringAmount=1.0`nFutureKey=42`n"
        $script:revision='a'*64
        $script:requests=[Collections.Generic.List[object]]::new()
        Mock Invoke-DuneDockerManager {
            param($Request)
            $script:requests.Add($Request)
            if($Request.action -eq 'status'){return @{ok=$true;data=@{services=@(@{component='game-1'});plan=@{games=@(@{partition=1;map='Survival_1'},@{partition=8;map='DeepDesert_1'})}}}}
            if($Request.action -eq 'map-settings.write'){$script:raw=$Request.raw}
            return @{ok=$true;data=@{raw=$script:raw;globalRaw=$script:raw.Replace("GatheringAmount=1.0","GatheringAmount=7");overrideKeys=@("gatheringamount");revision=$script:revision;overridden=$true;pendingRestart=$true;adapterReady=$true}}
        }
    }
    It 'returns the Global value alongside the selected map override' {
        $rule=(Get-DuneDockerMapSettings -Target '8').fields | Where-Object key -eq GatheringAmount
        $rule.mapOverride | Should -BeTrue
        $rule.globalValue | Should -Be '7'
        $rule.value | Should -Be '1.0'
    }
    It 'sends only the selected key when clearing an override' {
        $result=Save-DuneDockerMapSettings @{target='8';file='server';revision=$script:revision;updates=@{GatheringAmount=''};inherit=$false}
        $write=$script:requests | Where-Object action -eq 'map-settings.write'
        $write.raw | Should -Not -Match 'GatheringAmount='
        $write.raw | Should -Match 'FutureKey=42'
        $write.inherit | Should -BeFalse
    }
    It 'saves multiplayer cycle hours and respects explicit presets for the selected map' {
        $previous = $env:DST_HOSTING_BACKEND
        try {
            $env:DST_HOSTING_BACKEND = 'docker'
            $result = Save-DuneDockerMapSettings @{target='8';file='server';revision=$script:revision;updates=@{m_LandsraadCycleDurationInHoursDedicatedServer='72.5'};inherit=$false}
            ($result.fields | Where-Object key -eq m_LandsraadCycleDurationInHoursDedicatedServer).value | Should -BeExactly '72.5'
            $script:raw | Should -Not -Match 'SinglePlayer'
            foreach ($preset in 'Easy','Medium','Hard','Custom') {
                $result = Save-DuneDockerMapSettings @{target='8';file='server';revision=$script:revision;updates=@{DifficultyLevel=$preset};inherit=$false}
                ($result.fields | Where-Object key -eq DifficultyLevel).value | Should -BeExactly $preset
                ($result.fields | Where-Object key -eq CraftingCost).value | Should -BeExactly (@{Easy='0.2';Medium='0.5';Hard='0.8';Custom=''}[$preset])
                $script:raw | Should -Match 'DifficultyLevel=Custom'
                $script:raw | Should -Match 'FutureKey=42'
                $script:raw | Should -Match 'm_LandsraadCycleDurationInHoursDedicatedServer=72.5'
            }
            $script:raw | Should -Match 'GatheringAmount=1.0'
            $script:raw | Should -Not -Match 'DST-WorldRules|CraftingCost='
            {Save-DuneDockerMapSettings @{target='8';file='server';revision=$script:revision;updates=@{DifficultyLevel='Other'};inherit=$false}} | Should -Throw '*preset*'
            $writes = @($script:requests | Where-Object action -eq 'map-settings.write')
            $writes.Count | Should -Be 5
            @($writes | Where-Object target -ne '8').Count | Should -Be 0
        } finally { $env:DST_HOSTING_BACKEND=$previous }
    }
    It 'writes only the requested partition and preserves unknown values' {
        $result=Save-DuneDockerMapSettings @{target='8';file='server';revision=$script:revision;updates=@{GatheringAmount='2.5';PVPMode='NoPVP'};inherit=$false}
        $writes=@($script:requests|Where-Object action -eq 'map-settings.write')
        $writes.Count | Should -Be 1
        $writes[0].target | Should -BeExactly '8'
        $writes[0].raw | Should -Match 'GatheringAmount=2.5'
        $writes[0].raw | Should -Match 'PVPMode=NoPVP'
        $writes[0].raw | Should -Match 'FutureKey=42'
        $result.pendingRestart | Should -BeTrue
    }
    It 'provides validated PvP and Sandworm choices in the same custom settings schema' {
        $fields=@(Get-DuneDockerMapSettingFields -File server -Raw $script:raw)
        ($fields | Where-Object key -eq PVPMode).type | Should -Be 'select'
        ($fields | Where-Object key -eq PVPMode).options | Should -Be @('NoPVP','Limited','Full')
        ($fields | Where-Object key -eq SandwormConsequences).type | Should -Be 'select'
        {Save-DuneDockerMapSettings @{target='8';file='server';revision=$script:revision;updates=@{PVPMode='invalid'};inherit=$false}} | Should -Throw '*invalid*'
    }
    It 'offers Global defaults and only Hagga and Deep Desert gameplay scopes' {
        Mock Get-DuneDockerSettingsContext { @{ok=$true;native=@{plan=@{games=@(
            @{partition=1;map='Survival_1'},@{partition=2;map='Overmap'},@{partition=3;map='SH_Arrakeen'},
            @{partition=8;map='DeepDesert_1'},@{partition=9;map='CB_Story_Test'}
        )}}} }
        $targets=(Get-DuneDockerMapSettings).targets
        @($targets.id) | Should -Be @('global','1','8')
        {Get-DuneDockerMapSettings -Target '3'} | Should -Throw '*Global defaults*'
        {Save-DuneDockerMapSettings @{target='global';file='server';revision=$script:revision;inherit=$true}} | Should -Throw '*cannot inherit*'
    }
    It 'rejects stale or unsupported updates before writing' {
        {Save-DuneDockerMapSettings @{target='8';file='server';revision=('b'*64);updates=@{GatheringAmount='2'};inherit=$false}} | Should -Throw '*changed*'
        {Save-DuneDockerMapSettings @{target='8';file='server';revision=$script:revision;updates=@{Unknown='2'};inherit=$false}} | Should -Throw '*not editable*'
        @($script:requests|Where-Object action -eq 'map-settings.write').Count | Should -Be 0
    }
    It 'derives game fields from the supported schema without exposing startup commands or struct editors' {
        $fields=@(Get-DuneDockerMapSettingFields -File game -Raw '')
        $fields.Count | Should -BeGreaterThan 0
        @($fields|Where-Object {$_.structKey -or $_.consoleVar}).Count | Should -Be 0
        @($fields|Where-Object {$_.key -match 'password|token|secret'}).Count | Should -Be 0
    }

    It 'updates inherited landclaim limits while preserving explicit map limits and vertical limits' {
        $section = $script:DuneGcSecBuilding
        $script:raw = @"
[$section]
m_MaxNumLandclaimSegments=6
m_MaxLandclaimSegmentsPerMap=(((Name="PolarCap_1"), 9), ((Name="DeepDesert"), 6), ((Name="FutureMap"), 3))
m_MaxVerticalLandclaimSegments=2

[DST.LandclaimSegments]
InheritedLandclaimSegments=DeepDesert:6
"@
        $saveRequest = @{target='global';file='game';revision=$script:revision;updates=@{"$section||m_MaxNumLandclaimSegments"='24'};inherit=$false}
        Save-DuneDockerMapSettings $saveRequest | Out-Null
        $settings = Get-DuneIniEffective -Raw $script:raw
        $settings["$section||m_MaxNumLandclaimSegments"] | Should -Be '24'
        $settings["$section||m_MaxLandclaimSegmentsPerMap"] | Should -BeExactly '(((Name="PolarCap_1"), 9), ((Name="FutureMap"), 3), ((Name="HaggaBasin"), 24), ((Name="DeepDesert"), 24))'
        $settings["$section||m_MaxVerticalLandclaimSegments"] | Should -Be '2'
        $settings['DST.LandclaimSegments||InheritedLandclaimSegments'] | Should -Be 'HaggaBasin:24,DeepDesert:24'
    }
}
Describe 'Docker world rules' {
    It 'maps every stock threat control to SandwormSettings and preserves other values on a round trip' {
        $fields = (Get-DuneGameConfigSchemaApi).fields | Where-Object { $_.key -match 'Threat(Unit|PerSec)$' }
        $fields.Count | Should -Be 13
        $section = '/Script/DuneSandbox.SandwormSettings'
        $edits = foreach ($item in $fields) {
            $item.section | Should -BeExactly $section
            $item.file | Should -Be game
            $item.clientApply | Should -BeTrue
            @{section=$item.section; key=$item.key; value='0'; remove=$false}
        }
        $raw = ConvertTo-DuneIniManaged -Raw "[Other]`nUntouched=42`n" -Updates $edits
        $parsed = Get-DuneIniEffective -Raw $raw
        foreach ($item in $fields) { $parsed["$section||$($item.key)"] | Should -BeExactly '0' }
        $parsed['Other||Untouched'] | Should -BeExactly '42'
    }
    It 'allows an explicit Docker global PvP mode while keeping unrelated rules' {
        $before = $env:DST_HOSTING_BACKEND
        try {
            $env:DST_HOSTING_BACKEND='docker'
            $raw="[/Script/DuneSandbox.UserServerCustomSettings]`nPVPMode=Limited`nbAllowSandworms=False`n"
            $result=ConvertTo-DuneRetailServerSettingsUpdatedRaw -Raw $raw -Updates @{PVPMode='Full'}
            $result | Should -Match 'PVPMode=Full'
            $result | Should -Match 'bAllowSandworms=False'
        } finally { $env:DST_HOSTING_BACKEND=$before }
    }
}
