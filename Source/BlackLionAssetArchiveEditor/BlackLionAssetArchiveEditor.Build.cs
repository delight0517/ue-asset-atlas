using UnrealBuildTool;

public class BlackLionAssetArchiveEditor : ModuleRules
{
	public BlackLionAssetArchiveEditor(ReadOnlyTargetRules Target) : base(Target)
	{
		PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;
		PrivateDependencyModuleNames.AddRange(new string[] { "Core", "CoreUObject", "Engine", "Projects", "Slate", "SlateCore", "ToolMenus", "UnrealEd" });

		if (Target.Platform == UnrealTargetPlatform.Win64)
		{
			PrivateDependencyModuleNames.Add("LiveCoding");
		}
	}
}
