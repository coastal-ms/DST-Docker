BeforeAll {
    . (Join-Path $PSScriptRoot '_TestHelpers.ps1')
    Import-DstLib 'Gameplay.ps1'
    Import-DstLib 'GameplayPlayers.ps1'
    function Invoke-DuneSqlQuery { param($Ip,$Sql,$ReadOnly,$MaxRows,$TimeoutSec) }
}
Describe 'Missing item stat components' {
    It 'exposes empty ammo and refill controls only for known item types without writing' {
        Mock Invoke-DuneSqlQuery {
            if($Sql -match 'FROM dune.items') {
                return @{ok=$true;columns=@('id','template_id','current_ammo','water_amount','water_type','weapon_stats_missing','durability');rows=@(
                    @('1','SmugShot5','N/A','N/A','','t','N/A'),
                    @('2','Decajon','N/A','N/A','','t','N/A'),
                    @('3','CopperBar','N/A','N/A','','t','N/A'),
                    @('4','SmugShot5','17','N/A','','f','N/A'),
                    @('5','Decajon','N/A','3','None','t','N/A'),
                    @('6','HighCapacityLiterjon_06','N/A','N/A','','t','97.62'),
                    @('7','HighCapacityLiterjon_06','N/A','100','Blood','t','97.62')
                )}
            }
            return @{ok=$true;columns=@();rows=@()}
        }
        $result=Get-DunePlayerDetailLive -Ip '192.0.2.1' -PawnId 42 -ControllerId 43
        $result.ok | Should -BeTrue
        $result.inventory[0].current_ammo | Should -Be '0'
        $result.inventory[1].water_amount | Should -Be '0'
        $result.inventory[1].water_type | Should -Be 'Water'
        $result.inventory[1].water_capacity | Should -Be 10000
        $result.inventory[2].current_ammo | Should -Be 'N/A'
        $result.inventory[2].water_amount | Should -Be 'N/A'
        $result.inventory[3].current_ammo | Should -Be '17'
        $result.inventory[4].water_type | Should -Be 'Water'
        $result.inventory[4].water_amount | Should -Be '3'
        $result.inventory[5].water_type | Should -Be 'Water'
        $result.inventory[5].water_amount | Should -Be '0'
        $result.inventory[5].water_capacity | Should -Be 3000
        $result.inventory[5].durability | Should -Be '97.62'
        $result.inventory[6].water_type | Should -Be 'Blood'
        Should -Invoke Invoke-DuneSqlQuery -Times 3 -Exactly -ParameterFilter { $ReadOnly -eq $true }
    }

    It 'exposes both editors for every supported Literjon with an empty saved record' {
        $capacities = [ordered]@{
            Literjon = 1000; Literjon_03 = 1100; Literjon_04 = 1200; Literjon_05 = 1300
            Literjon_06 = 1400; Literjon_07 = 1500; Literjon_08 = 1600; Literjon_09 = 1700
            Literjon_T6 = 20000; Decajon = 10000
            HighCapacityLiterjon = 1500; HighCapacityLiterjon_02 = 1750; HighCapacityLiterjon_03 = 2000
            HighCapacityLiterjon_04 = 2250; HighCapacityLiterjon_05 = 2500; HighCapacityLiterjon_06 = 3000
        }
        $script:literjonRows = @(
            $id = 0
            foreach ($template in $capacities.Keys) {
                $id++
                ,@("$id", $template, 'N/A', '', 'N/A', 'N/A')
            }
        )
        Mock Invoke-DuneSqlQuery {
            if ($Sql -match 'FROM dune.items') {
                return @{ ok = $true; columns = @('id','template_id','water_amount','water_type','durability','max_durability'); rows = $script:literjonRows }
            }
            return @{ ok = $true; columns = @(); rows = @() }
        }
        $result = Get-DunePlayerDetailLive -Ip '192.0.2.1' -PawnId 42 -ControllerId 43
        $result.ok | Should -BeTrue
        $result.inventory.Count | Should -Be 16
        foreach ($item in $result.inventory) {
            $item.water_type | Should -Be 'Water' -Because $item.template_id
            $item.water_amount | Should -Be '0' -Because $item.template_id
            $item.water_capacity | Should -Be $capacities[$item.template_id] -Because $item.template_id
            $item.durability | Should -Be '0' -Because $item.template_id
            $item.max_durability | Should -Match '^\d+(\.\d+)?$' -Because $item.template_id
        }
    }
}
