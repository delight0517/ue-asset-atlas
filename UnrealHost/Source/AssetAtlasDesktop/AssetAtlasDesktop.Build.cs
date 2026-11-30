using UnrealBuildTool;

public class AssetAtlasDesktop : ModuleRules
{
    public AssetAtlasDesktop(ReadOnlyTargetRules Target) : base(Target)
    {
        PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;
        PublicDependencyModuleNames.AddRange(new string[] { "Core", "CoreUObject", "Engine", "Slate" });
    }
}
