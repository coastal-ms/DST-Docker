BeforeAll {
    . (Join-Path $PSScriptRoot '_TestHelpers.ps1')
    $server = Join-Path (Get-DstRepoRoot) 'app/server'
    . (Join-Path $server 'HttpServer.ps1')
    . (Join-Path $server 'lib/ApiContract.ps1')
    . (Join-Path $server 'lib/Capabilities.ps1')
}

Describe 'Docker portal route classification' {
    BeforeEach {
        $script:DuneRoutes.Clear()
        $script:DuneWsRoutes.Clear()
        Register-DuneRoute -Method GET -Path '/api/docker/setup' -Handler {}
        $route = $script:DuneRoutes[0]
        Mock Get-DuneRoutePolicyManifest { [pscustomobject]@{ groups = @() } }
    }

    It 'uses one classification pass for repeated authorization and context lookups on a route without a policy' {
        $owner = @{type='portal-account'; role='owner'}
        foreach ($i in 1..4) {
            Test-DuneDispatchPrincipalAccess -Route $route -Principal $owner | Should -BeTrue
            $ctx = @{}
            Add-DuneRouteContractContext -Route $route -RouteParams $ctx -Principal $owner -RequestId "request-$i"
            $ctx.routeClassification.classified | Should -BeFalse
            $ctx.routeClassification.currentAccess | Should -Be 'unclassified'
            $ctx.routeClassification.allowedPrincipalTypes.Count | Should -Be 0
            $ctx.requestId | Should -Be "request-$i"
        }
        $route.Classification | Should -BeNullOrEmpty
        foreach ($type in 'anonymous','api-key','discord') {
            Test-DuneRoutePrincipalAccess -Route $route -Principal @{type=$type} | Should -BeFalse
        }
        Should -Invoke Get-DuneRoutePolicyManifest -Times 1 -Exactly
    }

    It 'honors an existing classification and checks each caller independently' {
        $route.Classification = @{ classified=$true; currentAccess='owner-admin' }
        Test-DuneRoutePrincipalAccess $route @{type='portal-account';role='owner'} | Should -BeTrue
        Test-DuneRoutePrincipalAccess $route @{type='portal-account';role='player'} | Should -BeFalse
        Should -Invoke Get-DuneRoutePolicyManifest -Times 0
    }

    It 'refreshes once after HTTP and WebSocket registrations and on explicit refresh' {
        [void](Get-DuneRouteClassification $route)
        Register-DuneRoute -Method GET -Path '/api/docker/maps' -Handler {}
        [void](Get-DuneRouteClassification $route)
        [void](Get-DuneRouteClassification $script:DuneRoutes[1])
        Should -Invoke Get-DuneRoutePolicyManifest -Times 2 -Exactly
        Register-DuneWebSocket -Path '/ws/test' -Handler {}
        [void](Get-DuneRouteClassification $script:DuneWsRoutes[0])
        [void](Get-DuneRouteClassification $route)
        Should -Invoke Get-DuneRoutePolicyManifest -Times 3 -Exactly
        Update-DuneRouteClassifications
        [void](Get-DuneRouteClassification $route)
        Should -Invoke Get-DuneRoutePolicyManifest -Times 4 -Exactly
    }

    It 'does not reuse a partial pass if loading the policy fails' {
        [void](Get-DuneRouteClassification $route)
        Mock Get-DuneRoutePolicyManifest { throw 'policy unavailable' }
        { Update-DuneRouteClassifications } | Should -Throw '*policy unavailable*'
        { Get-DuneRouteClassification $route } | Should -Throw '*policy unavailable*'
        Mock Get-DuneRoutePolicyManifest { [pscustomobject]@{ groups = @() } }
        (Get-DuneRouteClassification $route).classified | Should -BeFalse
    }
}
