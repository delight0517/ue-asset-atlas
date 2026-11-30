<#
.SYNOPSIS
Switches UnrealHost quality between Low (fast startup, lightweight) and High (Lumen/high-res).
#>
param(
    [Parameter(Mandatory=$true)]
    [ValidateSet('Low', 'High')]
    [string]$Quality
)

$RepoRoot = Split-Path -Parent $PSScriptRoot
$EngineIni = Join-Path $RepoRoot 'UnrealHost\Config\DefaultEngine.ini'
$UserIni = Join-Path $RepoRoot 'UnrealHost\Config\DefaultGameUserSettings.ini'

if ($Quality -eq 'Low') {
    Set-Content -Path $EngineIni -Value @"
[/Script/EngineSettings.GameMapsSettings]
GameDefaultMap=/Game/Maps/AssetAtlasQA
GlobalDefaultGameMode=/Script/Engine.GameModeBase

[/Script/EngineSettings.GeneralProjectSettings]
ProjectID=1E3AA3924A7D4C16B8D8F5463F3130B5
ProjectName=UE Asset Atlas
ProjectVersion=0.1.0
Description=Standalone Unreal Engine Asset Atlas runtime.
CompanyName=Black Lion 3D Team

[/Script/WindowsTargetPlatform.WindowsTargetSettings]
DefaultGraphicsRHI=DefaultGraphicsRHI_DX11

[/Script/Engine.RendererSettings]
r.DynamicGlobalIlluminationMethod=0
r.ReflectionMethod=0
r.Shadow.Virtual.Enable=0
r.Lumen.HardwareRayTracing=False
r.ScreenPercentage=65
r.Nanite=False
r.AllowStaticLighting=False
"@ -Encoding UTF8

    Set-Content -Path $UserIni -Value @"
[/Script/Engine.GameUserSettings]
ResolutionSizeX=960
ResolutionSizeY=540
LastUserConfirmedResolutionSizeX=960
LastUserConfirmedResolutionSizeY=540
FullscreenMode=2
LastConfirmedFullscreenMode=2
PreferredFullscreenMode=2
FrameRateLimit=60.000000
Version=5

[ScalabilityGroups]
sg.ResolutionQuality=65.000000
sg.ViewDistanceQuality=0
sg.AntiAliasingQuality=0
sg.ShadowQuality=0
sg.GlobalIlluminationQuality=0
sg.ReflectionQuality=0
sg.PostProcessQuality=0
sg.TextureQuality=1
sg.EffectsQuality=0
sg.FoliageQuality=0
sg.ShadingQuality=0
"@ -Encoding UTF8
} else {
    Set-Content -Path $EngineIni -Value @"
[/Script/EngineSettings.GameMapsSettings]
GameDefaultMap=/Game/Maps/AssetAtlasQA
GlobalDefaultGameMode=/Script/Engine.GameModeBase

[/Script/EngineSettings.GeneralProjectSettings]
ProjectID=1E3AA3924A7D4C16B8D8F5463F3130B5
ProjectName=UE Asset Atlas
ProjectVersion=0.1.0
Description=Standalone Unreal Engine Asset Atlas runtime.
CompanyName=Black Lion 3D Team

[/Script/WindowsTargetPlatform.WindowsTargetSettings]
DefaultGraphicsRHI=DefaultGraphicsRHI_DX12

[/Script/Engine.RendererSettings]
r.DynamicGlobalIlluminationMethod=1
r.ReflectionMethod=1
r.Shadow.Virtual.Enable=1
r.ScreenPercentage=100
"@ -Encoding UTF8

    Set-Content -Path $UserIni -Value @"
[/Script/Engine.GameUserSettings]
ResolutionSizeX=1920
ResolutionSizeY=1080
LastUserConfirmedResolutionSizeX=1920
LastUserConfirmedResolutionSizeY=1080
FullscreenMode=2
LastConfirmedFullscreenMode=2
PreferredFullscreenMode=2
FrameRateLimit=60.000000
Version=5

[ScalabilityGroups]
sg.ResolutionQuality=100.000000
sg.ViewDistanceQuality=3
sg.AntiAliasingQuality=3
sg.ShadowQuality=3
sg.GlobalIlluminationQuality=3
sg.ReflectionQuality=3
sg.PostProcessQuality=3
sg.TextureQuality=3
sg.EffectsQuality=3
sg.FoliageQuality=3
sg.ShadingQuality=3
"@ -Encoding UTF8
}

Write-Output "ATLAS_QUALITY_SET: $Quality"
