BeforeAll {
    . (Join-Path $PSScriptRoot '_TestHelpers.ps1')
    Import-DstLib 'DockerRoutes.ps1'
    Import-DstLib 'Gameplay.ps1'
    Import-DstLib 'Database.ps1'
    Import-DstLib 'Landsraad.ps1'
    Import-DstRoute 'CrossMapRestore.ps1'
    $script:AppDir = Join-Path (Get-DstRepoRoot) 'app'
    function global:Write-DuneJson { param($Response, $Body) }
    function global:Write-DuneError { param($Response, $Status, $Message) }
}

Describe 'Docker cross-map restoration' {
    It 'qualifies only the exact GET and PUT routes' {
        $path = '/api/gameconfig/cross-map-restore'
        Test-DuneDockerRouteQualified GET $path | Should -BeTrue
        Test-DuneDockerRouteQualified PUT $path | Should -BeTrue
        Test-DuneDockerRouteQualified POST $path | Should -BeFalse
        Test-DuneDockerRouteQualified PUT "$path/extra" | Should -BeFalse
        Test-DuneDockerOwnerHostRoute PUT $path | Should -BeFalse
    }

    It 'checks the stored definitions using separate read-only statements' {
        Mock Invoke-DuneSqlQuery {
            if ($Sql -match 'AS applied') {
                return @{ok=$true;rowCount=1;columns=@('applied');rows=,@('f')}
            }
            @{ok=$true;rowCount=1;columns=@('enabled','compatible','stock');rows=,@('t','t','f')}
        }
        $state = Get-DuneDockerCrossMapRestoreState -Ip docker
        $state.enabled | Should -BeTrue
        $state.applied | Should -BeFalse
        $state.supported | Should -BeFalse
        Should -Invoke Invoke-DuneSqlQuery -Times 2 -Exactly -ParameterFilter { $ReadOnly -and $Sql.Trim() -match '(?s)^[^;]+;\s*$' }
    }

    It 'returns the native transaction receipt for a verified change' {
        Mock Get-DuneDbContext { @{ok=$true;ip='docker'} }
        Mock Write-DuneJson { $Body }
        Mock Invoke-DuneSqlQuery {
            @{ok=$true;rowCount=1;rows=,@('{"ok":true,"available":true,"supported":true,"enabled":true,"applied":true}')}
        }
        (Invoke-DuneDockerCrossMapRestore -Action enable).enabled | Should -BeTrue
        Should -Invoke Invoke-DuneSqlQuery -Times 1 -Exactly -ParameterFilter {
            -not $ReadOnly -and $Sql -match 'BEGIN READ WRITE;' -and $Sql -match "action constant text := 'enable';"
        }
    }
}

Describe 'Docker Landsraad current-term receipts' {
    It 'reports the affected Houses from the structured result' {
        Mock Invoke-DuneSqlQuery { @{ok=$true;rowCount=1;columns=@('term_id','updated');rows=,@('12','25')} }
        $receipt = Set-DuneLandsraadCurrentTermGoal -Ip docker -Goal 5500
        $receipt.ok | Should -BeTrue
        $receipt.term_id | Should -Be 12
        $receipt.updated | Should -Be 25
        $receipt.goal_amount | Should -Be 5500
        Should -Invoke Invoke-DuneSqlQuery -Times 1 -Exactly -ParameterFilter {
            -not $ReadOnly -and $Sql -match 'goal_amount = 5500::int' -and $Sql -match 'landsraad_load_current_term'
        }
    }

    It 'reports that the next term will pick up a saved goal when no current term exists' {
        Mock Invoke-DuneSqlQuery { @{ok=$true;rowCount=1;columns=@('term_id','updated');rows=,@($null,'0')} }
        $receipt = Set-DuneLandsraadCurrentTermGoal -Ip docker -Goal 5500
        $receipt.ok | Should -BeTrue
        $receipt.skipped | Should -BeTrue
    }
}
