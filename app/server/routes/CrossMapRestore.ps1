function Get-DuneDockerCrossMapRestoreState {
    param([string]$Ip)

    # Docker's read-only transport accepts one SELECT per request. Only the
    # enable/disable path needs the transactional SQL used by Windows DST.
    $probe = @'
WITH functions AS (
    SELECT to_regprocedure('dune.base_backup_get_available_backups(bigint)') AS list_oid,
           to_regprocedure('dune.base_backup_get_data(bigint)') AS data_oid
)
SELECT to_regclass('dune.dst_cross_map_restore') IS NOT NULL AS enabled,
       (SELECT count(*) = 2 FROM pg_proc p JOIN pg_language l ON l.oid = p.prolang
        WHERE p.proowner = current_user::regrole AND NOT p.prosecdef
          AND ((p.oid = list_oid AND l.lanname = 'sql') OR (p.oid = data_oid AND l.lanname = 'plpgsql')))
       AND to_regclass('dune.bbt_regions_v1') IS NULL
       AND to_regclass('dune.edrilia_test11_rollback') IS NULL
       AND to_regclass('dune.edrilia_crossmap_rollback') IS NULL AS compatible,
       COALESCE(
           cardinality(string_to_array(pg_get_functiondef(list_oid), ', a.map)::availablebasebackup')) = 2
           AND cardinality(string_to_array(pg_get_functiondef(data_oid), '(select map from actors where id = (totem_data).totem_actor_id)')) = 2
           AND strpos(pg_get_functiondef(list_oid), 'bb.player_id = base_backup_get_available_backups.in_player_id') > 0
           AND strpos(pg_get_functiondef(data_oid), 'in_base_backup_id bigint') > 0, false) AS stock
FROM functions;
'@
    $result = Invoke-DuneSqlQuery -Ip $Ip -Sql $probe -ReadOnly $true -TimeoutSec 15 -MaxRows 1
    if (-not $result.ok) { throw $result.error }
    $row = (ConvertTo-DuneRowMaps -Result $result)[0]
    if (-not $row -or $result.rowCount -ne 1) { throw 'The battlegroup did not return a cross-map restoration state.' }

    $enabled = $row['enabled'] -eq 't'
    $applied = $false
    $updateAvailable = $false
    if ($enabled) {
        # Match the patch transaction search path so pg_get_functiondef renders the same type names.
        $receipt = Invoke-DuneSqlQuery -Ip $Ip -ReadOnly $true -TimeoutSec 15 -MaxRows 1 -Sql @'
WITH definition_context AS MATERIALIZED (
    SELECT set_config('search_path', 'pg_catalog, dune', true) AS active_path
)
SELECT count(*) = 2 AND coalesce(bool_and(
    CASE WHEN active_path = 'pg_catalog, dune' THEN (
        function_oid IN (to_regprocedure('dune.base_backup_get_available_backups(bigint)'), to_regprocedure('dune.base_backup_get_data(bigint)'))
        AND pg_get_functiondef(function_oid) = applied_sql
    ) IS TRUE ELSE false END
), false) AS applied,
coalesce(bool_or(
    strpos(applied_sql, '.dimension_index = destination.dimension_index') = 0 OR
    strpos(applied_sql, CASE WHEN function_oid = to_regprocedure('dune.base_backup_get_available_backups(bigint)')
        THEN '.dimension_index = a.dimension_index'
        ELSE '.dimension_index = source.dimension_index' END) = 0
), false) AS update_available
FROM definition_context CROSS JOIN dune.dst_cross_map_restore;
'@
        if (-not $receipt.ok) { throw $receipt.error }
        $receiptRow = (ConvertTo-DuneRowMaps -Result $receipt)[0]
        $applied = $receiptRow['applied'] -eq 't'
        $updateAvailable = $applied -and $receiptRow['update_available'] -eq 't'
    }
    @{ok=$true; available=$true; enabled=$enabled; applied=$applied; updateAvailable=$updateAvailable; supported=($row['compatible'] -eq 't' -and ($applied -or $row['stock'] -eq 't'))}
}

function Invoke-DuneDockerCrossMapRestore {
    param($Response, [ValidateSet('status','enable','disable')][string]$Action)

    $ctx = Get-DuneDbContext -SkipGuestRecovery
    if (-not $ctx.ok) {
        if ($Action -eq 'status') { Write-DuneJson -Response $Response -Body @{ok=$true;available=$false;message=$ctx.message} }
        else { Write-DuneError -Response $Response -Status $ctx.status -Message $ctx.message }
        return
    }

    try {
        if ($Action -eq 'status') {
            $state = Get-DuneDockerCrossMapRestoreState -Ip $ctx.ip
        } else {
            $path = Join-Path $script:AppDir 'data/docker-cross-map-restore.sql'
            $sql = (Get-Content -LiteralPath $path -Raw -ErrorAction Stop).
                Replace('__DST_ACTION__', $Action).Replace('__DST_TRANSACTION__', 'READ WRITE')
            $result = Invoke-DuneSqlQuery -Ip $ctx.ip -Sql $sql -ReadOnly $false -MaxRows 1 -TimeoutSec 20
            if (-not $result.ok) { throw $result.error }
            if ($result.rowCount -ne 1) { throw 'The battlegroup did not verify the saved cross-map restoration state.' }
            $state = [string]$result.rows[0][0] | ConvertFrom-Json -ErrorAction Stop
            if ($state.ok -ne $true -or $state.enabled -ne ($Action -eq 'enable') -or $state.applied -ne $state.enabled) {
                throw 'The battlegroup did not verify the saved cross-map restoration state.'
            }
        }
        Write-DuneJson -Response $Response -Body $state
    } catch {
        $status = if ($Action -eq 'status') { 503 } else { 409 }
        Write-DuneError -Response $Response -Status $status -Message $_.Exception.Message
    }
}

Register-DuneRoute -Method GET -Path '/api/gameconfig/cross-map-restore' -Handler {
    param($req, $res)
    Invoke-DuneDockerCrossMapRestore -Response $res -Action status
}

Register-DuneRoute -Method PUT -Path '/api/gameconfig/cross-map-restore' -Handler {
    param($req, $res, $routeParams, $body)
    if ($body -isnot [hashtable] -or $body.Count -ne 1 -or $body['enabled'] -isnot [bool]) {
        Write-DuneError -Response $res -Status 400 -Message 'enabled must be a JSON boolean.'
        return
    }
    Invoke-DuneDockerCrossMapRestore -Response $res -Action $(if ($body.enabled) { 'enable' } else { 'disable' })
}
