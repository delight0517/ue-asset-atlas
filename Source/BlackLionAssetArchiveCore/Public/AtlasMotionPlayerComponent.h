#pragma once

#include "CoreMinimal.h"
#include "Components/ActorComponent.h"
#include "AtlasMotionPlayerComponent.generated.h"

class UAnimInstance;
class UAnimMontage;
class UAnimSequenceBase;
class USkeletalMeshComponent;

UENUM(BlueprintType)
enum class EAtlasMotionSlot : uint8
{
	Idle,
	Walk,
	Run,
	Jump,
	Attack,
	Block,
	Push,
	Heal,
	HitReact,
	Dodge,
	Interact,
	Sleep,
	Emote
};

USTRUCT(BlueprintType)
struct BLACKLIONASSETARCHIVECORE_API FAtlasMotionMontageBinding
{
	GENERATED_BODY()

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Atlas Motion")
	EAtlasMotionSlot Slot = EAtlasMotionSlot::Attack;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Atlas Motion")
	TObjectPtr<USkeletalMeshComponent> TargetMesh = nullptr;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Atlas Motion")
	TObjectPtr<UAnimMontage> Montage = nullptr;
};

USTRUCT(BlueprintType)
struct BLACKLIONASSETARCHIVECORE_API FAtlasMotionSequenceBinding
{
	GENERATED_BODY()

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Atlas Motion")
	EAtlasMotionSlot Slot = EAtlasMotionSlot::Attack;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Atlas Motion")
	TObjectPtr<USkeletalMeshComponent> TargetMesh = nullptr;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Atlas Motion")
	TObjectPtr<UAnimSequenceBase> Sequence = nullptr;
};

UCLASS(ClassGroup = (Atlas), BlueprintType, Blueprintable, meta = (BlueprintSpawnableComponent))
class BLACKLIONASSETARCHIVECORE_API UAtlasMotionPlayerComponent : public UActorComponent
{
	GENERATED_BODY()

public:
	UAtlasMotionPlayerComponent();

	UPROPERTY(EditAnywhere, BlueprintReadOnly, Category = "Atlas Motion|Locomotion")
	TMap<EAtlasMotionSlot, TObjectPtr<UAnimSequenceBase>> MotionClips;

	UPROPERTY(EditAnywhere, BlueprintReadOnly, Category = "Atlas Motion|Actions")
	TMap<EAtlasMotionSlot, TObjectPtr<UAnimSequenceBase>> ActionSequences;

	UPROPERTY(EditAnywhere, BlueprintReadOnly, Category = "Atlas Motion|Actions")
	TMap<EAtlasMotionSlot, TObjectPtr<UAnimMontage>> ActionMontages;

	UPROPERTY(EditAnywhere, BlueprintReadOnly, Category = "Atlas Motion|Actions")
	TArray<FAtlasMotionSequenceBinding> TargetedSequences;

	UPROPERTY(EditAnywhere, BlueprintReadOnly, Category = "Atlas Motion|Actions")
	TArray<FAtlasMotionMontageBinding> TargetedMontages;

	UPROPERTY(EditAnywhere, BlueprintReadOnly, Category = "Atlas Motion|Actions")
	FName ActionSlotName = TEXT("DefaultSlot");

	UFUNCTION(BlueprintPure, Category = "Atlas Motion")
	UAnimSequenceBase* GetMotionClip(EAtlasMotionSlot Slot) const;

	UFUNCTION(BlueprintCallable, Category = "Atlas Motion")
	bool PlayAction(EAtlasMotionSlot Slot, float PlayRate = 1.0f);

	UFUNCTION(BlueprintCallable, Category = "Atlas Motion")
	void StopActions(float BlendOutSeconds = 0.15f);

private:
	UAnimMontage* PlaySequenceOnMesh(USkeletalMeshComponent* Mesh, UAnimSequenceBase* Sequence, float PlayRate) const;
	bool PlayMontageOnMesh(USkeletalMeshComponent* Mesh, UAnimMontage* Montage, float PlayRate) const;
	void RememberActionMontage(EAtlasMotionSlot Slot, USkeletalMeshComponent* Mesh, UAnimMontage* Montage);
	void GetOwnerMeshes(TArray<USkeletalMeshComponent*>& OutMeshes) const;
	bool PlayActionLocal(EAtlasMotionSlot Slot, float PlayRate);

	UFUNCTION(NetMulticast, Reliable)
	void MulticastPlayAction(EAtlasMotionSlot Slot, float PlayRate);

	UFUNCTION(NetMulticast, Unreliable)
	void MulticastStopActions(float BlendOutSeconds);

	void StopActionsLocal(float BlendOutSeconds);

	UPROPERTY(Transient)
	TArray<FAtlasMotionMontageBinding> ActiveActionMontages;
};



