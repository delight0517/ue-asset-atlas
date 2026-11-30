#include "Modules/ModuleManager.h"
#include "Editor.h"
#include "Subsystems/EditorAssetSubsystem.h"
#include "AssetToolsModule.h"
#include "IAssetTools.h"
#include "AssetImportTask.h"
#include "Factories/FbxSceneImportFactory.h"
#include "Factories/FbxSceneImportOptions.h"
#include "Factories/FbxSceneImportOptionsStaticMesh.h"
#include "Factories/MaterialFactoryNew.h"
#include "FileUtilities/ZipArchiveReader.h"
#include "HAL/PlatformFileManager.h"
#include "HAL/PlatformProcess.h"
#include "HAL/PlatformMisc.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "Materials/Material.h"
#include "MaterialEditingLibrary.h"
#include "Materials/MaterialExpressionTextureSample.h"
#include "Materials/MaterialExpressionComponentMask.h"
#include "Engine/Texture2D.h"
#include "Engine/World.h"
#include "EngineUtils.h"
#include "Engine/Blueprint.h"
#include "Engine/SimpleConstructionScript.h"
#include "Engine/SCS_Node.h"
#include "Components/StaticMeshComponent.h"
#include "AssetRegistry/AssetData.h"

namespace
{
    constexpr int32 MaxArchiveFiles = 2000;
    constexpr int64 MaxArchiveBytesOnDisk = 2LL * 1024 * 1024 * 1024;
    constexpr int64 MaxExtractedFileBytes = 512LL * 1024 * 1024;

    enum class ETextureRole : uint8 { BaseColor, Normal, Roughness, Metallic, AO, ORM, ARM, MRA };

    struct FTextureEntry
    {
        FString Key;
        ETextureRole Role;
        UTexture2D* Texture = nullptr;
    };

    FString SafeToken(FString Value)
    {
        for (TCHAR& Ch : Value)
        {
            if (!(FChar::IsAlnum(Ch) || Ch == TEXT('_') || Ch == TEXT('-')))
            {
                Ch = TEXT('_');
            }
        }
        while (Value.Contains(TEXT("__")))
        {
            Value.ReplaceInline(TEXT("__"), TEXT("_"));
        }
        return Value.IsEmpty() ? TEXT("Asset") : Value.Left(80);
    }

    bool IsImageExtension(const FString& Ext)
    {
        static const TSet<FString> Supported = {
            TEXT("png"), TEXT("jpg"), TEXT("jpeg"), TEXT("tif"), TEXT("tiff"),
            TEXT("tga"), TEXT("bmp"), TEXT("exr"), TEXT("dds"), TEXT("webp")
        };
        return Supported.Contains(Ext.ToLower());
    }

    bool IsSafeArchivePath(const FString& Name)
    {
        if (Name.IsEmpty() || Name.StartsWith(TEXT("/")) || Name.StartsWith(TEXT("\\")) || Name.Contains(TEXT(":")))
        {
            return false;
        }
        FString Normalized = Name;
        Normalized.ReplaceInline(TEXT("\\"), TEXT("/"));
        TArray<FString> Parts;
        Normalized.ParseIntoArray(Parts, TEXT("/"), false);
        for (const FString& Part : Parts)
        {
            if (Part.IsEmpty() || Part == TEXT(".") || Part == TEXT(".."))
            {
                return false;
            }
        }
        return true;
    }

    FString DropSourceRoot(const FString& Name)
    {
        return FPaths::Combine(FPaths::ProjectSavedDir(), TEXT("AssetAtlasDrop"), SafeToken(Name));
    }

    bool ExtractZip(const FString& ZipPath, const FString& Destination, TArray<FString>& OutFBX, TArray<FString>& OutImages, FString& Error)
    {
        const int64 ZipSize = IFileManager::Get().FileSize(*ZipPath);
        if (ZipSize <= 0 || ZipSize > MaxArchiveBytesOnDisk)
        {
            Error = TEXT("ZIP is empty or exceeds the 2 GiB source size limit.");
            return false;
        }

        IFileHandle* Handle = FPlatformFileManager::Get().GetPlatformFile().OpenRead(*ZipPath);
        if (!Handle)
        {
            Error = TEXT("Could not read ZIP archive.");
            return false;
        }
        FZipArchiveReader Reader(Handle);
        if (!Reader.IsValid())
        {
            Error = TEXT("ZIP archive is invalid.");
            return false;
        }

        const TArray<FString> Names = Reader.GetFileNames();
        if (Names.Num() == 0 || Names.Num() > MaxArchiveFiles)
        {
            Error = TEXT("ZIP entry count is empty or exceeds the 2,000 file limit.");
            return false;
        }

        IPlatformFile& Platform = FPlatformFileManager::Get().GetPlatformFile();
        Platform.CreateDirectoryTree(*Destination);
        int64 TotalExtracted = 0;
        for (const FString& RawName : Names)
        {
            if (!IsSafeArchivePath(RawName))
            {
                Error = FString::Printf(TEXT("Unsafe path in ZIP: %s"), *RawName);
                return false;
            }

            const FString Ext = FPaths::GetExtension(RawName, false).ToLower();
            if (Ext != TEXT("fbx") && Ext != TEXT("blend") && !IsImageExtension(Ext))
            {
                continue;
            }

            TArray<uint8> Bytes;
            if (!Reader.TryReadFile(RawName, Bytes))
            {
                Error = FString::Printf(TEXT("Could not extract: %s"), *RawName);
                return false;
            }
            if (Bytes.Num() > MaxExtractedFileBytes || TotalExtracted + Bytes.Num() > MaxArchiveBytesOnDisk * 2)
            {
                Error = TEXT("ZIP expands beyond the supported size limit.");
                return false;
            }

            TotalExtracted += Bytes.Num();
            FString RelativeName = RawName;
            RelativeName.ReplaceInline(TEXT("\\"), TEXT("/"));
            const FString FullPath = FPaths::ConvertRelativePathToFull(FPaths::Combine(Destination, RelativeName));
            const FString FullRoot = FPaths::ConvertRelativePathToFull(Destination);
            if (!FPaths::IsUnderDirectory(FullPath, FullRoot))
            {
                Error = FString::Printf(TEXT("ZIP path escaped its extraction folder: %s"), *RawName);
                return false;
            }
            IFileManager::Get().MakeDirectory(*FPaths::GetPath(FullPath), true);
            if (!FFileHelper::SaveArrayToFile(Bytes, *FullPath))
            {
                Error = FString::Printf(TEXT("Could not write extracted file: %s"), *RawName);
                return false;
            }

            if (Ext == TEXT("fbx")) OutFBX.Add(FullPath);
            else if (Ext == TEXT("blend")) { /* imported as a scene only when no FBX was included */ }
            else OutImages.Add(FullPath);
        }
        OutFBX.Sort();
        OutImages.Sort();

        // A ZIP containing only a .blend scene is accepted and converted through Blender.
        if (OutFBX.IsEmpty())
        {
            for (const FString& Name : Names)
            {
                if (FPaths::GetExtension(Name, false).Equals(TEXT("blend"), ESearchCase::IgnoreCase))
                {
                    FString Relative = Name;
                    Relative.ReplaceInline(TEXT("\\"), TEXT("/"));
                    const FString BlendPath = FPaths::ConvertRelativePathToFull(FPaths::Combine(Destination, Relative));
                    if (FPaths::IsUnderDirectory(BlendPath, FPaths::ConvertRelativePathToFull(Destination)))
                    {
                        OutFBX.Add(BlendPath);
                    }
                }
            }
        }
        if (OutFBX.IsEmpty())
        {
            Error = TEXT("ZIP contains no FBX or Blender .blend scene.");
            return false;
        }
        return true;
    }

    FString QuoteArg(const FString& Value)
    {
        FString Escaped = Value;
        Escaped.ReplaceInline(TEXT("\""), TEXT("\\\""));
        return FString::Printf(TEXT("\"%s\""), *Escaped);
    }

    FString FindBlenderExecutable()
    {
        const FString EnvPath = FPlatformMisc::GetEnvironmentVariable(TEXT("BLENDER_EXE"));
        if (!EnvPath.IsEmpty() && FPaths::FileExists(EnvPath))
        {
            return EnvPath;
        }
        const FString ProgramFiles = FPlatformMisc::GetEnvironmentVariable(TEXT("ProgramFiles"));
        const TArray<FString> Candidates = {
            FPaths::Combine(ProgramFiles, TEXT("Blender Foundation/Blender 5.0/blender.exe")),
            FPaths::Combine(ProgramFiles, TEXT("Blender Foundation/Blender 4.5/blender.exe")),
            FPaths::Combine(ProgramFiles, TEXT("Blender Foundation/Blender 4.4/blender.exe")),
            FPaths::Combine(ProgramFiles, TEXT("Blender Foundation/Blender 4.3/blender.exe"))
        };
        for (const FString& Candidate : Candidates)
        {
            if (FPaths::FileExists(Candidate)) return Candidate;
        }
        return FString();
    }

    bool ConvertBlendToFBX(const FString& BlendPath, FString& OutFBX, FString& Error)
    {
        const FString Blender = FindBlenderExecutable();
        if (Blender.IsEmpty())
        {
            Error = TEXT("Blender executable not found. Set the BLENDER_EXE environment variable and restart Unreal Editor.");
            return false;
        }

        const FString OutputDir = FPaths::Combine(FPaths::GetPath(BlendPath), TEXT("AssetAtlas_UE_Export"));
        IFileManager::Get().MakeDirectory(*OutputDir, true);
        OutFBX = FPaths::Combine(OutputDir, FPaths::GetBaseFilename(BlendPath) + TEXT(".fbx"));
        const FString ScriptPath = FPaths::Combine(OutputDir, TEXT("asset_atlas_export_blend.py"));
        const FString Script =
            TEXT("import bpy, sys\n")
            TEXT("args = sys.argv[sys.argv.index('--') + 1:]\n")
            TEXT("target = args[0]\n")
            TEXT("bpy.ops.export_scene.fbx(filepath=target, use_selection=False, object_types={'EMPTY','MESH','ARMATURE'}, ")
            TEXT("use_mesh_modifiers=True, use_custom_props=True, add_leaf_bones=False, bake_anim=False, ")
            TEXT("path_mode='COPY', embed_textures=True, axis_forward='-Z', axis_up='Y')\n");
        if (!FFileHelper::SaveStringToFile(Script, *ScriptPath))
        {
            Error = TEXT("Could not write the temporary Blender export script.");
            return false;
        }

        const FString Args = FString::Printf(TEXT("--background %s --python %s -- %s"),
            *QuoteArg(BlendPath), *QuoteArg(ScriptPath), *QuoteArg(OutFBX));
        FProcHandle Proc = FPlatformProcess::CreateProc(*Blender, *Args, true, true, true, nullptr, 0, *OutputDir, nullptr);
        if (!Proc.IsValid())
        {
            Error = TEXT("Could not start Blender in background mode.");
            return false;
        }
        FPlatformProcess::WaitForProc(Proc);
        int32 ReturnCode = -1;
        FPlatformProcess::GetProcReturnCode(Proc, &ReturnCode);
        FPlatformProcess::CloseProc(Proc);
        if (ReturnCode != 0 || !FPaths::FileExists(OutFBX))
        {
            Error = FString::Printf(TEXT("Blender FBX export failed (exit code %d)."), ReturnCode);
            return false;
        }
        return true;
    }

    FString TextureKeyFor(const FString& FileStem, ETextureRole& OutRole, bool& bFoundRole)
    {
        FString Key = FileStem.ToLower();
        Key.RemoveFromStart(TEXT("t_"));
        Key.RemoveFromStart(TEXT("texture_"));
        const TArray<TPair<FString, ETextureRole>> Suffixes = {
            { TEXT("_ambientocclusion"), ETextureRole::AO }, { TEXT("_occlusion"), ETextureRole::AO },
            { TEXT("_basecolor"), ETextureRole::BaseColor }, { TEXT("_base_color"), ETextureRole::BaseColor },
            { TEXT("_albedo"), ETextureRole::BaseColor }, { TEXT("_diffuse"), ETextureRole::BaseColor },
            { TEXT("_roughness"), ETextureRole::Roughness }, { TEXT("_metallic"), ETextureRole::Metallic },
            { TEXT("_metalness"), ETextureRole::Metallic }, { TEXT("_normalgl"), ETextureRole::Normal },
            { TEXT("_normaldx"), ETextureRole::Normal }, { TEXT("_normal"), ETextureRole::Normal },
            { TEXT("_nrm"), ETextureRole::Normal }, { TEXT("_rough"), ETextureRole::Roughness },
            { TEXT("_metal"), ETextureRole::Metallic }, { TEXT("_ao"), ETextureRole::AO },
            { TEXT("_orm"), ETextureRole::ORM }, { TEXT("_arm"), ETextureRole::ARM },
            { TEXT("_mra"), ETextureRole::MRA }, { TEXT("_color"), ETextureRole::BaseColor },
            { TEXT("_diff"), ETextureRole::BaseColor }, { TEXT("_bc"), ETextureRole::BaseColor }
        };
        for (const auto& Suffix : Suffixes)
        {
            if (Key.EndsWith(Suffix.Key))
            {
                OutRole = Suffix.Value;
                bFoundRole = true;
                Key.LeftChopInline(Suffix.Key.Len());
                return Key;
            }
        }
        bFoundRole = false;
        return Key;
    }

    FString NormalizeMaterialKey(FString Value)
    {
        Value = Value.ToLower();
        Value.RemoveFromStart(TEXT("m_"));
        Value.RemoveFromStart(TEXT("mi_"));
        Value.RemoveFromStart(TEXT("material_"));
        Value.ReplaceInline(TEXT(" "), TEXT("_"));
        Value.ReplaceInline(TEXT("-"), TEXT("_"));
        return Value;
    }

    TArray<FTextureEntry> ImportTextures(const TArray<FString>& ImagePaths, const FString& ContentPath)
    {
        TArray<FTextureEntry> Entries;
        if (ImagePaths.IsEmpty()) return Entries;

        TArray<UAssetImportTask*> Tasks;
        for (const FString& Path : ImagePaths)
        {
            UAssetImportTask* Task = NewObject<UAssetImportTask>();
            Task->Filename = Path;
            Task->DestinationPath = ContentPath;
            Task->bAutomated = true;
            Task->bSave = true;
            Tasks.Add(Task);
        }
        FAssetToolsModule& AssetToolsModule = FModuleManager::LoadModuleChecked<FAssetToolsModule>(TEXT("AssetTools"));
        AssetToolsModule.Get().ImportAssetTasks(Tasks);

        for (int32 Index = 0; Index < Tasks.Num(); ++Index)
        {
            const FString Stem = FPaths::GetBaseFilename(ImagePaths[Index]);
            ETextureRole Role = ETextureRole::BaseColor;
            bool bFoundRole = false;
            const FString Key = TextureKeyFor(Stem, Role, bFoundRole);
            if (!bFoundRole) continue;

            for (UObject* Imported : Tasks[Index]->GetObjects())
            {
                if (UTexture2D* Texture = Cast<UTexture2D>(Imported))
                {
                    Texture->SRGB = (Role == ETextureRole::BaseColor);
                    if (Role == ETextureRole::Normal)
                    {
                        Texture->SRGB = false;
                        Texture->CompressionSettings = TC_Normalmap;
                    }
                    Texture->PostEditChange();
                    Entries.Add({ Key, Role, Texture });
                }
            }
        }
        return Entries;
    }

    UTexture2D* FindTexture(const TArray<FTextureEntry>& Textures, const FString& MaterialName, const FString& AssetName, ETextureRole Role)
    {
        const FString MatKey = NormalizeMaterialKey(MaterialName);
        const FString AssetKey = NormalizeMaterialKey(AssetName);
        TArray<FString> CandidateKeys;
        for (const FTextureEntry& Entry : Textures)
        {
            if (Entry.Role != Role && !(Role == ETextureRole::Roughness && Entry.Role == ETextureRole::ORM) &&
                !(Role == ETextureRole::AO && (Entry.Role == ETextureRole::ORM || Entry.Role == ETextureRole::ARM)) &&
                !(Role == ETextureRole::Metallic && (Entry.Role == ETextureRole::ORM || Entry.Role == ETextureRole::MRA)))
            {
                continue;
            }
            const FString Key = NormalizeMaterialKey(Entry.Key);
            if (Key == MatKey || Key == AssetKey || MatKey.Contains(Key) || Key.Contains(MatKey))
            {
                return Entry.Texture;
            }
            if (!CandidateKeys.Contains(Key)) CandidateKeys.Add(Key);
        }
        if (CandidateKeys.Num() == 1)
        {
            for (const FTextureEntry& Entry : Textures)
            {
                if (Entry.Role == Role || (Role == ETextureRole::Roughness && Entry.Role == ETextureRole::ORM) ||
                    (Role == ETextureRole::AO && (Entry.Role == ETextureRole::ORM || Entry.Role == ETextureRole::ARM)) ||
                    (Role == ETextureRole::Metallic && (Entry.Role == ETextureRole::ORM || Entry.Role == ETextureRole::MRA)))
                {
                    return Entry.Texture;
                }
            }
        }
        return nullptr;
    }

    UMaterialExpressionTextureSample* AddTextureSample(UMaterial* Material, UTexture2D* Texture, bool bNormal, int32 X, int32 Y)
    {
        if (!Material || !Texture) return nullptr;
        UMaterialExpressionTextureSample* Sample = Cast<UMaterialExpressionTextureSample>(
            UMaterialEditingLibrary::CreateMaterialExpression(Material, UMaterialExpressionTextureSample::StaticClass(), X, Y));
        if (!Sample) return nullptr;
        Sample->Texture = Texture;
        if (bNormal)
        {
            Sample->SamplerType = SAMPLERTYPE_Normal;
            Texture->SRGB = false;
            Texture->CompressionSettings = TC_Normalmap;
            Texture->PostEditChange();
        }
        else if (Texture->CompressionSettings != TC_Default)
        {
            Texture->SRGB = false;
            Texture->PostEditChange();
        }
        return Sample;
    }

    void ConnectPackedMask(UMaterial* Material, UMaterialExpressionTextureSample* Sample, bool bR, bool bG, bool bB, EMaterialProperty Property, int32 X, int32 Y)
    {
        UMaterialExpressionComponentMask* Mask = Cast<UMaterialExpressionComponentMask>(
            UMaterialEditingLibrary::CreateMaterialExpression(Material, UMaterialExpressionComponentMask::StaticClass(), X, Y));
        if (!Mask) return;
        Mask->R = bR;
        Mask->G = bG;
        Mask->B = bB;
        UMaterialEditingLibrary::ConnectMaterialExpressions(Sample, TEXT(""), Mask, TEXT("Input"));
        UMaterialEditingLibrary::ConnectMaterialProperty(Mask, TEXT(""), Property);
    }

    void ApplyTextureMapsToBlueprint(UBlueprint* Blueprint, const TArray<FTextureEntry>& Textures, const FString& AssetName)
    {
        if (!Blueprint || !Blueprint->SimpleConstructionScript || Textures.IsEmpty()) return;
        TArray<USCS_Node*> Nodes = Blueprint->SimpleConstructionScript->GetAllNodes();
        for (USCS_Node* Node : Nodes)
        {
            UStaticMeshComponent* MeshComponent = Node ? Cast<UStaticMeshComponent>(Node->ComponentTemplate) : nullptr;
            if (!MeshComponent || !MeshComponent->GetStaticMesh()) continue;
            for (int32 Slot = 0; Slot < MeshComponent->GetNumMaterials(); ++Slot)
            {
                UMaterial* Material = Cast<UMaterial>(MeshComponent->GetMaterial(Slot));
                if (!Material) continue; // Leave imported material instances untouched rather than discarding their parameters.

                const FString MaterialName = Material->GetName();
                UTexture2D* BaseColor = FindTexture(Textures, MaterialName, AssetName, ETextureRole::BaseColor);
                UTexture2D* Normal = FindTexture(Textures, MaterialName, AssetName, ETextureRole::Normal);
                UTexture2D* Roughness = FindTexture(Textures, MaterialName, AssetName, ETextureRole::Roughness);
                UTexture2D* Metallic = FindTexture(Textures, MaterialName, AssetName, ETextureRole::Metallic);
                UTexture2D* AO = FindTexture(Textures, MaterialName, AssetName, ETextureRole::AO);
                UTexture2D* ORM = FindTexture(Textures, MaterialName, AssetName, ETextureRole::ORM);
                UTexture2D* ARM = FindTexture(Textures, MaterialName, AssetName, ETextureRole::ARM);
                UTexture2D* MRA = FindTexture(Textures, MaterialName, AssetName, ETextureRole::MRA);

                if (!(BaseColor || Normal || Roughness || Metallic || AO || ORM || ARM || MRA)) continue;
                Material->Modify();
                if (BaseColor)
                {
                    if (UMaterialExpressionTextureSample* Sample = AddTextureSample(Material, BaseColor, false, -500, 0))
                        UMaterialEditingLibrary::ConnectMaterialProperty(Sample, TEXT(""), MP_BaseColor);
                }
                if (Normal)
                {
                    if (UMaterialExpressionTextureSample* Sample = AddTextureSample(Material, Normal, true, -500, 220))
                        UMaterialEditingLibrary::ConnectMaterialProperty(Sample, TEXT(""), MP_Normal);
                }
                if (Roughness)
                {
                    if (UMaterialExpressionTextureSample* Sample = AddTextureSample(Material, Roughness, false, -500, 440))
                        UMaterialEditingLibrary::ConnectMaterialProperty(Sample, TEXT(""), MP_Roughness);
                }
                if (Metallic)
                {
                    if (UMaterialExpressionTextureSample* Sample = AddTextureSample(Material, Metallic, false, -500, 660))
                        UMaterialEditingLibrary::ConnectMaterialProperty(Sample, TEXT(""), MP_Metallic);
                }
                if (AO)
                {
                    if (UMaterialExpressionTextureSample* Sample = AddTextureSample(Material, AO, false, -500, 880))
                        UMaterialEditingLibrary::ConnectMaterialProperty(Sample, TEXT(""), MP_AmbientOcclusion);
                }
                UTexture2D* Packed = ORM ? ORM : (ARM ? ARM : MRA);
                if (Packed)
                {
                    if (UMaterialExpressionTextureSample* Sample = AddTextureSample(Material, Packed, false, -800, 900))
                    {
                        // ORM: R=AO, G=Roughness, B=Metallic. ARM uses the same channels;
                        // MRA: R=Metallic, G=Roughness, B=AO.
                        const bool bMRA = MRA != nullptr;
                        ConnectPackedMask(Material, Sample, bMRA, false, false, bMRA ? MP_Metallic : MP_AmbientOcclusion, -560, 900);
                        ConnectPackedMask(Material, Sample, false, true, false, MP_Roughness, -560, 1080);
                        ConnectPackedMask(Material, Sample, false, false, true, bMRA ? MP_AmbientOcclusion : MP_Metallic, -560, 1260);
                    }
                }
                Material->PostEditChange();
                Material->MarkPackageDirty();
                MeshComponent->SetMaterial(Slot, Material);
            }
        }
        Blueprint->MarkPackageDirty();
    }

    TArray<UObject*> ImportSceneFBX(const FString& FBXPath, const FString& DestinationPath)
    {
        UFbxSceneImportFactory* Factory = NewObject<UFbxSceneImportFactory>(GetTransientPackage());
        Factory->SceneImportOptions = NewObject<UFbxSceneImportOptions>(Factory);
        Factory->SceneImportOptions->HierarchyType = EFBXSceneOptionsCreateHierarchyType::FBXSOCHT_CreateBlueprint;
        Factory->SceneImportOptions->bCreateContentFolderHierarchy = true;
        Factory->SceneImportOptions->bImportAsDynamic = false;
        Factory->SceneImportOptions->bBakePivotInVertex = false;
        Factory->SceneImportOptionsStaticMesh = NewObject<UFbxSceneImportOptionsStaticMesh>(Factory);
        Factory->SceneImportOptionsStaticMesh->bAutoGenerateCollision = true;
        Factory->SceneImportOptionsStaticMesh->bGenerateLightmapUVs = true;
        Factory->SceneImportOptionsStaticMesh->bRemoveDegenerates = true;

        UWorld* EditorWorld = GEditor ? GEditor->GetEditorWorldContext().World() : nullptr;
        TSet<TWeakObjectPtr<AActor>> ExistingActors;
        if (EditorWorld)
        {
            for (TActorIterator<AActor> It(EditorWorld); It; ++It)
            {
                ExistingActors.Add(*It);
            }
        }

        UAssetImportTask* Task = NewObject<UAssetImportTask>(GetTransientPackage());
        Task->Filename = FBXPath;
        Task->DestinationPath = DestinationPath;
        Task->bAutomated = true;
        Task->bSave = true;
        Task->Factory = Factory;
        Task->Options = Factory->SceneImportOptions;

        TArray<UAssetImportTask*> Tasks = { Task };
        FAssetToolsModule& AssetToolsModule = FModuleManager::LoadModuleChecked<FAssetToolsModule>(TEXT("AssetTools"));
        AssetToolsModule.Get().ImportAssetTasks(Tasks);
        TArray<UObject*> ImportedObjects = Task->GetObjects();
        if (EditorWorld)
        {
            TSet<UClass*> ImportedSceneClasses;
            for (UObject* Object : ImportedObjects)
            {
                if (UBlueprint* Blueprint = Cast<UBlueprint>(Object))
                {
                    if (Blueprint->GeneratedClass)
                    {
                        ImportedSceneClasses.Add(Blueprint->GeneratedClass);
                    }
                }
            }
            // FBX Scene Import creates a temporary in-level scene actor while building the
            // hierarchy Blueprint. Remove only that import-generated instance; the viewport
            // drop pipeline places the returned Blueprint at the actual cursor hit position.
            for (TActorIterator<AActor> It(EditorWorld); It; ++It)
            {
                AActor* Actor = *It;
                if (!ExistingActors.Contains(Actor) && ImportedSceneClasses.Contains(Actor->GetClass()))
                {
                    Actor->Destroy();
                }
            }
        }
        return ImportedObjects;
    }

    void ImportDroppedFiles(const TArray<FString>& Files, TArray<FAssetData>& OutAssets)
    {
        UEditorAssetSubsystem* EditorAssets = GEditor ? GEditor->GetEditorSubsystem<UEditorAssetSubsystem>() : nullptr;
        if (!EditorAssets) return;

        for (const FString& InputPath : Files)
        {
            const FString Ext = FPaths::GetExtension(InputPath, false).ToLower();
            if (Ext != TEXT("zip") && Ext != TEXT("blend")) continue;

            const FString AssetName = SafeToken(FPaths::GetBaseFilename(InputPath));
            const FString SourceRoot = DropSourceRoot(AssetName + TEXT("_") + FGuid::NewGuid().ToString(EGuidFormats::Digits));
            TArray<FString> FBXPaths;
            TArray<FString> ImagePaths;
            FString Error;
            if (Ext == TEXT("zip"))
            {
                if (!ExtractZip(InputPath, SourceRoot, FBXPaths, ImagePaths, Error))
                {
                    UE_LOG(LogTemp, Warning, TEXT("Asset Atlas drop import failed for %s: %s"), *InputPath, *Error);
                    continue;
                }
            }
            else
            {
                IFileManager::Get().MakeDirectory(*SourceRoot, true);
                FString CopiedBlend = FPaths::Combine(SourceRoot, FPaths::GetCleanFilename(InputPath));
                if (!IFileManager::Get().Copy(*CopiedBlend, *InputPath, true, true))
                {
                    UE_LOG(LogTemp, Warning, TEXT("Asset Atlas could not preserve source .blend: %s"), *InputPath);
                    continue;
                }
                FString FBXPath;
                if (!ConvertBlendToFBX(CopiedBlend, FBXPath, Error))
                {
                    UE_LOG(LogTemp, Warning, TEXT("Asset Atlas .blend conversion failed: %s"), *Error);
                    continue;
                }
                FBXPaths.Add(FBXPath);
                IFileManager::Get().FindFilesRecursive(ImagePaths, *FPaths::GetPath(FBXPath), TEXT("*.*"), true, false);
                ImagePaths.RemoveAll([](const FString& Path) { return !IsImageExtension(FPaths::GetExtension(Path, false)); });
            }

            if (FBXPaths.IsEmpty()) continue;
            const FString ContentRoot = TEXT("/Game/AssetAtlas/Drop/") + AssetName;
            const FString TexturePath = ContentRoot + TEXT("/Textures");
            TArray<FTextureEntry> Textures = ImportTextures(ImagePaths, TexturePath);

            for (int32 Index = 0; Index < FBXPaths.Num(); ++Index)
            {
                FString SceneFBX = FBXPaths[Index];
                if (FPaths::GetExtension(SceneFBX, false).Equals(TEXT("blend"), ESearchCase::IgnoreCase))
                {
                    FString ConvertedFBX;
                    if (!ConvertBlendToFBX(SceneFBX, ConvertedFBX, Error))
                    {
                        UE_LOG(LogTemp, Warning, TEXT("Asset Atlas could not convert zipped Blender scene %s: %s"), *SceneFBX, *Error);
                        continue;
                    }
                    SceneFBX = ConvertedFBX;
                    TArray<FString> ConvertedImages;
                    IFileManager::Get().FindFilesRecursive(ConvertedImages, *FPaths::GetPath(ConvertedFBX), TEXT("*.*"), true, false);
                    for (const FString& ImagePath : ConvertedImages)
                    {
                        if (IsImageExtension(FPaths::GetExtension(ImagePath, false)))
                        {
                            ImagePaths.AddUnique(ImagePath);
                        }
                    }
                    TArray<FTextureEntry> ConvertedTextures = ImportTextures(ConvertedImages, TexturePath);
                    Textures.Append(ConvertedTextures);
                }
                const FString ScenePath = ContentRoot + TEXT("/Scenes/") + SafeToken(FPaths::GetBaseFilename(SceneFBX));
                TArray<UObject*> Imported = ImportSceneFBX(SceneFBX, ScenePath);
                for (UObject* Object : Imported)
                {
                    if (UBlueprint* Blueprint = Cast<UBlueprint>(Object))
                    {
                        ApplyTextureMapsToBlueprint(Blueprint, Textures, AssetName);
                        OutAssets.Add(FAssetData(Blueprint));
                    }
                    else if (UStaticMesh* Mesh = Cast<UStaticMesh>(Object))
                    {
                        OutAssets.Add(FAssetData(Mesh));
                    }
                }
            }
        }
    }
}

class FAssetAtlasDropModule : public IModuleInterface
{
public:
    virtual void StartupModule() override
    {
        if (GEditor)
        {
            RegisterDropHook();
        }
        else
        {
            PostEngineInitHandle = FCoreDelegates::GetOnPostEngineInit().AddRaw(this, &FAssetAtlasDropModule::RegisterDropHook);
        }
    }

    virtual void ShutdownModule() override
    {
        FCoreDelegates::GetOnPostEngineInit().Remove(PostEngineInitHandle);
        if (GEditor)
        {
            if (UEditorAssetSubsystem* EditorAssets = GEditor->GetEditorSubsystem<UEditorAssetSubsystem>())
            {
                EditorAssets->GetOnExtractAssetFromFile().RemoveAll(this);
            }
        }
    }

private:
    void RegisterDropHook()
    {
        if (!GEditor) return;
        if (UEditorAssetSubsystem* EditorAssets = GEditor->GetEditorSubsystem<UEditorAssetSubsystem>())
        {
            EditorAssets->GetOnExtractAssetFromFile().AddRaw(this, &FAssetAtlasDropModule::ExtractAssetDataFromFiles);
        }
    }

    void ExtractAssetDataFromFiles(const TArray<FString>& Files, TArray<FAssetData>& AssetDataArray)
    {
        ImportDroppedFiles(Files, AssetDataArray);
    }

    FDelegateHandle PostEngineInitHandle;
};

IMPLEMENT_MODULE(FAssetAtlasDropModule, BlackLionAssetArchiveDrop)
