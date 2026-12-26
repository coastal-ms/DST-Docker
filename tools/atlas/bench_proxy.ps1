# Used only by bench_docker.py in an isolated Docker fixture.
$ErrorActionPreference='Stop'
. ./app/server/lib/Atlas.ps1
. ./app/server/lib/DockerAtlas.ps1
. ./app/server/lib/PlayerAccess.ps1
function Write-DuneError { param($Response,$Status,$Message) throw $Message }
while ($null -ne ($viewer=[Console]::ReadLine())) {
    $request=@{Headers=@{'X-DST-Atlas-Viewer'=$viewer.PadLeft(17,'0');'Accept-Encoding'='gzip'}}
    $response=@{Headers=@{};OutputStream=[IO.MemoryStream]::new()}
    $principal=@{type='linked-player';role='player';account=@{id=$viewer}}
    Invoke-DuneAtlasProxy -Request $request -Response $response -Principal $principal -Path '/state' -Method GET
    if ($response.StatusCode -ne 200 -or $response.Headers['Content-Encoding'] -ne 'gzip') { throw 'Unexpected player response' }
    [Console]::WriteLine('OK')
}
