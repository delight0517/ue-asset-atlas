#include "AtlasMotionPlayerComponent.h"

#include "Animation/AnimInstance.h"
#include "Animation/AnimMontage.h"
#include "Animation/AnimSequenceBase.h"
#include "Components/SkeletalMeshComponent.h"
#include "GameFramework/Actor.h"

UAtlasMotionPlayerComponent::UAtlasMotionPlayerComponent()
{
	PrimaryComponentTick.bCanEverTick = false;
	SetIsReplicatedByDefault(true);
}

UAnimSequenceBase* UAtlasMotionPlayerComponent::GetMotionClip(EAtlasMotionSlot Slot) const
{
	const TObjectPtr<UAnimSequenceBase>* Clip = MotionClips.Find(Slot);
	return Clip ? Clip->Get() : nullptr;
}

void UAtlasMotionPlayerComponent::GetOwnerMeshes(TArray<USkeletalMeshComponent*>& OutMeshes) const
{
	OutMeshes.Reset();
	AActor* Owner = GetOwner();
	if (!Owner)
	{
		return;
	}
	Owner->GetComponents<USkeletalMeshComponent>(OutMeshes);
	OutMeshes.RemoveAll([](const USkeletalMeshComponent* Mesh)
	{
		return Mesh == nullptr || !Mesh->GetSkeletalMeshAsset() || !Mesh->GetAnimInstance();
	});
}

UAnimMontage* UAtlasMotionPlayerComponent::PlaySequenceOnMesh(USkeletalMeshComponent* Mesh, UAnimSequenceBase* Sequence, float PlayRate) const
{
	if (!Mesh || !Sequence || !Mesh->GetSkeletalMeshAsset())
	{
		return nullptr;
	}
	const USkeleton* MeshSkeleton = Mesh->GetSkeletalMeshAsset()->GetSkeleton();
	const USkeleton* SequenceSkeleton = Sequence->GetSkeleton();
	if (!MeshSkeleton || !SequenceSkeleton || MeshSkeleton != SequenceSkeleton)
	{
		return nullptr;
	}
	UAnimInstance* AnimInstance = Mesh->GetAnimInstance();
	return AnimInstance ? AnimInstance->PlaySlotAnimationAsDynamicMontage(
		Sequence, ActionSlotName, 0.10f, 0.15f, FMath::Max(0.01f, PlayRate), 1, 0.1f, 0.0f) : nullptr;
}

bool UAtlasMotionPlayerComponent::PlayMontageOnMesh(USkeletalMeshComponent* Mesh, UAnimMontage* Montage, float PlayRate) const
{
	if (!Mesh || !Montage || !Mesh->GetSkeletalMeshAsset())
	{
		return false;
	}
	const USkeleton* MeshSkeleton = Mesh->GetSkeletalMeshAsset()->GetSkeleton();
	const USkeleton* MontageSkeleton = Montage->GetSkeleton();
	if (!MeshSkeleton || !MontageSkeleton || MeshSkeleton != MontageSkeleton)
	{
		return false;
	}
	UAnimInstance* AnimInstance = Mesh->GetAnimInstance();
	return AnimInstance && AnimInstance->Montage_Play(Montage, FMath::Max(0.01f, PlayRate)) > 0.0f;
}

void UAtlasMotionPlayerComponent::RememberActionMontage(EAtlasMotionSlot Slot, USkeletalMeshComponent* Mesh, UAnimMontage* Montage)
{
	if (!Mesh || !Montage)
	{
		return;
	}
	ActiveActionMontages.RemoveAll([Slot, Mesh](const FAtlasMotionMontageBinding& Entry)
	{
		return Entry.Slot == Slot && Entry.TargetMesh == Mesh;
	});
	FAtlasMotionMontageBinding& Entry = ActiveActionMontages.AddDefaulted_GetRef();
	Entry.Slot = Slot;
	Entry.TargetMesh = Mesh;
	Entry.Montage = Montage;
}

bool UAtlasMotionPlayerComponent::PlayAction(EAtlasMotionSlot Slot, float PlayRate)
{
	AActor* Owner = GetOwner();
	if (!Owner)
	{
		return false;
	}
	if (Owner->GetIsReplicated())
	{
		if (!Owner->HasAuthority() || !PlayActionLocal(Slot, PlayRate))
		{
			return false;
		}
		MulticastPlayAction(Slot, PlayRate);
		return true;
	}
	return PlayActionLocal(Slot, PlayRate);
}

void UAtlasMotionPlayerComponent::MulticastPlayAction_Implementation(EAtlasMotionSlot Slot, float PlayRate)
{
	AActor* Owner = GetOwner();
	if (Owner && Owner->HasAuthority())
	{
		return;
	}
	PlayActionLocal(Slot, PlayRate);
}

bool UAtlasMotionPlayerComponent::PlayActionLocal(EAtlasMotionSlot Slot, float PlayRate)
{
	bool bPlayed = false;
	bool bHasTargetedSequence = false;
	for (const FAtlasMotionSequenceBinding& Binding : TargetedSequences)
	{
		if (Binding.Slot != Slot || !Binding.TargetMesh || !Binding.Sequence)
		{
			continue;
		}
		bHasTargetedSequence = true;
		if (UAnimMontage* DynamicMontage = PlaySequenceOnMesh(Binding.TargetMesh, Binding.Sequence, PlayRate))
		{
			RememberActionMontage(Slot, Binding.TargetMesh, DynamicMontage);
			bPlayed = true;
		}
	}
	if (bHasTargetedSequence)
	{
		return bPlayed;
	}

	bool bHasTargetedMontage = false;
	for (const FAtlasMotionMontageBinding& Binding : TargetedMontages)
	{
		if (Binding.Slot != Slot || !Binding.TargetMesh || !Binding.Montage)
		{
			continue;
		}
		bHasTargetedMontage = true;
		if (PlayMontageOnMesh(Binding.TargetMesh, Binding.Montage, PlayRate))
		{
			RememberActionMontage(Slot, Binding.TargetMesh, Binding.Montage);
			bPlayed = true;
		}
	}
	if (bHasTargetedMontage)
	{
		return bPlayed;
	}

	TArray<USkeletalMeshComponent*> Meshes;
	GetOwnerMeshes(Meshes);
	const TObjectPtr<UAnimSequenceBase>* Sequence = ActionSequences.Find(Slot);
	if (Sequence && Sequence->Get())
	{
		for (USkeletalMeshComponent* Mesh : Meshes)
		{
			if (UAnimMontage* DynamicMontage = PlaySequenceOnMesh(Mesh, Sequence->Get(), PlayRate))
			{
				RememberActionMontage(Slot, Mesh, DynamicMontage);
				bPlayed = true;
			}
		}
		if (bPlayed)
		{
			return true;
		}
	}

	const TObjectPtr<UAnimMontage>* Montage = ActionMontages.Find(Slot);
	if (!Montage || !Montage->Get())
	{
		return false;
	}
	for (USkeletalMeshComponent* Mesh : Meshes)
	{
		if (PlayMontageOnMesh(Mesh, Montage->Get(), PlayRate))
		{
			RememberActionMontage(Slot, Mesh, Montage->Get());
			bPlayed = true;
		}
	}
	return bPlayed;
}

void UAtlasMotionPlayerComponent::StopActions(float BlendOutSeconds)
{
	AActor* Owner = GetOwner();
	if (!Owner)
	{
		return;
	}
	if (Owner->GetIsReplicated())
	{
		if (!Owner->HasAuthority())
		{
			return;
		}
		StopActionsLocal(BlendOutSeconds);
		MulticastStopActions(BlendOutSeconds);
		return;
	}
	StopActionsLocal(BlendOutSeconds);
}

void UAtlasMotionPlayerComponent::MulticastStopActions_Implementation(float BlendOutSeconds)
{
	AActor* Owner = GetOwner();
	if (Owner && Owner->HasAuthority())
	{
		return;
	}
	StopActionsLocal(BlendOutSeconds);
}

void UAtlasMotionPlayerComponent::StopActionsLocal(float BlendOutSeconds)
{
	for (const FAtlasMotionMontageBinding& Entry : ActiveActionMontages)
	{
		if (Entry.TargetMesh && Entry.Montage)
		{
			if (UAnimInstance* AnimInstance = Entry.TargetMesh->GetAnimInstance())
			{
				AnimInstance->Montage_Stop(FMath::Max(0.0f, BlendOutSeconds), Entry.Montage);
			}
		}
	}
	ActiveActionMontages.Reset();
}
