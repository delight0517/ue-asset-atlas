using UnrealBuildTool;

public class AssetAtlasDesktopEditorTarget : TargetRules
{
    public AssetAtlasDesktopEditorTarget(TargetInfo Target) : base(Target)
    {
        Type = TargetType.Editor;
        DefaultBuildSettings = BuildSettingsVersion.V7;
        IncludeOrderVersion = EngineIncludeOrderVersion.Unreal5_8;
        ExtraModuleNames.Add("AssetAtlasDesktop");
    }
}

