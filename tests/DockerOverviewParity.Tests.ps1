BeforeAll {
    . (Join-Path $PSScriptRoot '_TestHelpers.ps1')
    Import-DstLib 'DockerManager.ps1'
    Import-DstLib 'RestartSchedule.ps1'
    function global:Invoke-DuneSqlQuery {param($Ip,$ReadOnly,$Sql)}
    function global:ConvertTo-DuneRowMaps {param($Result);$Result.rows}
    function global:Invoke-WithDuneLock {param($Name,$TimeoutSec,$Script); & $Script}
}
Describe 'Docker Overview current observations' {
    It 'distinguishes known loading and unloading without guessing from readiness' {
        $service=@{component='game-4';state='running';desiredState='running';gameReady=$false}
        Get-DuneDockerGamePhase $service @{phase='completed'} | Should -Be 'Configuring'
        Get-DuneDockerGamePhase $service @{phase='running';action='maps.start';partition=4} | Should -Be 'Starting'
        Get-DuneDockerGamePhase $service @{phase='running';action='maps.stop';partition=4} | Should -Be 'Unloading'
        $service.desiredState='stopped'
        Get-DuneDockerGamePhase $service @{phase='completed'} | Should -Be 'Unloading'
        $service.desiredState='running';$service.gameReady=$true
        Get-DuneDockerGamePhase $service @{phase='completed'} | Should -Be 'Running'
    }
    It 'distinguishes unstarted maps from maps that exited during a failed cascade' {
        $operation=@{action='services.start';phase='failed';startedAt=200;waitingForMap='Overmap'}
        $service=@{component='game-1';state='exited';desiredState='running';startedAt=100}
        Get-DuneDockerGamePhase $service $operation | Should -Be 'Pending'
        $service.startedAt=210
        Get-DuneDockerGamePhase $service $operation | Should -Be 'Failed'
    }
    It 'shows an old exit as queued and a new exit as failed during restart' {
        $service=@{component='game-41';state='exited';desiredState='running';startedAt=100}
        $operation=@{action='services.restart';phase='running';startedAt=200}
        Get-DuneDockerGamePhase $service $operation | Should -Be 'Queued'
        $service.startedAt=210
        Get-DuneDockerGamePhase $service $operation | Should -Be 'Failed'
    }
    BeforeEach {
        $script:state=Get-DuneRestartScheduleDefault
        $script:state.latestBuild='121';$script:state.installedBuild='120';$script:state.updateAvailable=$true
        Mock Get-DuneRestartSchedule {$script:state}
        Mock Save-DuneRestartSchedule {}
    }
    It 'clears the stale update flag after observing the installed build without a network lookup' {
        Sync-DuneFuncomInstalledBuild -InstalledBuild '121' | Should -BeTrue
        $script:state.updateAvailable | Should -BeFalse
        $script:state.installedBuild | Should -Be '121'
        Should -Invoke Save-DuneRestartSchedule -Times 1
        Sync-DuneFuncomInstalledBuild -InstalledBuild '121' | Should -BeFalse
    }
    It 'preserves a genuine update and ignores an invalid installed observation' {
        Sync-DuneFuncomInstalledBuild -InstalledBuild '119' | Should -BeTrue
        $script:state.updateAvailable | Should -BeTrue
        Sync-DuneFuncomInstalledBuild -InstalledBuild '' | Should -BeFalse
        $script:state.installedBuild | Should -Be '119'
    }
    It 'counts each online account in its current running partition instead of its admission server' {
        Mock Invoke-DuneSqlQuery {@{ok=$true;rows=@(@{partition_id='8';players='2'},@{partition_id='3';players='1'})}}
        $metadata=@{database=@{health='healthy';state='running'};services=@(
            @{component='game-8';state='running'},
            @{component='game-1';state='running'},
            @{component='game-3';state='exited'}
        )}
        $counts=Get-DuneDockerPlayerCounts -Metadata $metadata
        $counts[8] | Should -Be 2
        $counts[1] | Should -Be 0
        $counts.ContainsKey(3) | Should -BeFalse
        Should -Invoke Invoke-DuneSqlQuery -Times 1 -ParameterFilter {
            $ReadOnly -and $Ip -eq 'docker' -and $Sql -match 'DISTINCT ON \(ps.account_id\)' -and
            $Sql -match 'COALESCE\(NULLIF\(pawn.partition_id, 0\), NULLIF\(controller.partition_id, 0\)\)'
        }
    }
    It 'does not turn a failed database observation into a zero-player result' {
        Mock Invoke-DuneSqlQuery {@{ok=$false}}
        $metadata=@{database=@{health='healthy';state='running'};services=@(@{component='game-1';state='running';gameServerId=('A'*22)})}
        (Get-DuneDockerPlayerCounts -Metadata $metadata).Count | Should -Be 0
    }
}
