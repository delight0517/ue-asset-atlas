using UnrealBuildTool;

public class BlackLionAssetArchiveDrop : ModuleRules
{
    public BlackLionAssetArchiveDrop(ReadOnlyTargetRules Target) : base(Target)
    {
        PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;
        PrivateDependencyModuleNames.AddRange(new string[]
        {
            "Core", "CoreUObject", "Engine", "UnrealEd", "EditorSubsystem",
            "AssetTools", "AssetRegistry", "FileUtilities", "MaterialEditor",
            "Projects", "Kismet", "KismetCompiler"
        });
    }
}
