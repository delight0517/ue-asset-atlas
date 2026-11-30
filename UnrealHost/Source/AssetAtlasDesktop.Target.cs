using UnrealBuildTool;

public class AssetAtlasDesktopTarget : TargetRules
{
    public AssetAtlasDesktopTarget(TargetInfo Target) : base(Target)
    {
        Type = TargetType.Game;
        DefaultBuildSettings = BuildSettingsVersion.V7;
        IncludeOrderVersion = EngineIncludeOrderVersion.Unreal5_8;
        ExtraModuleNames.Add("AssetAtlasDesktop");
    }
}

