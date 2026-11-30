#include "Modules/ModuleManager.h"

#include "HAL/PlatformMisc.h"
#include "HAL/PlatformProcess.h"
#include "Engine/Engine.h"
#include "HAL/IConsoleManager.h"
#include "Misc/CoreDelegates.h"
#include "Misc/Paths.h"
#include "Misc/SecureHash.h"
#include "Framework/Application/SlateApplication.h"
#if WITH_DEV_AUTOMATION_TESTS
#include "Misc/AutomationTest.h"
#endif

#if PLATFORM_WINDOWS
#include "Windows/AllowWindowsPlatformTypes.h"
#include <Windows.h>
#include "Windows/HideWindowsPlatformTypes.h"
#endif

namespace
{
	TAutoConsoleVariable<float> CVarAssetAtlasBackgroundFPSLimit(
		TEXT("AssetAtlas.BackgroundFPSLimit"),
		12.0f,
		TEXT("Maximum frame rate while Asset Atlas is not the active application. Values are clamped to 1..30."),
		ECVF_Default);

	class FAssetAtlasDesktopModule final : public FDefaultGameModuleImpl
	{
	public:
		virtual void StartupModule() override
		{
			FDefaultGameModuleImpl::StartupModule();

#if PLATFORM_WINDOWS
			FString CanonicalBaseDir = FPaths::ConvertRelativePathToFull(FPlatformProcess::BaseDir());
			FPaths::NormalizeDirectoryName(CanonicalBaseDir);
			CanonicalBaseDir.ToLowerInline();
			FTCHARToUTF8 BaseDirUtf8(*CanonicalBaseDir);
			const FString MutexName = FString::Printf(
				TEXT("Local\\UEAssetAtlasDesktop_%s"),
				*FMD5::HashBytes(reinterpret_cast<const uint8*>(BaseDirUtf8.Get()), BaseDirUtf8.Length()));

			::SetLastError(ERROR_SUCCESS);
			HANDLE CreatedMutex = ::CreateMutexW(nullptr, 0, *MutexName);
			if (!CreatedMutex)
			{
				const uint32 ErrorCode = ::GetLastError();
				UE_LOG(LogTemp, Error, TEXT("[AssetAtlas.SingleInstance] mutex_create_failed=true error=%u; exiting to protect app state."), ErrorCode);
				FPlatformMisc::RequestExit(true);
				return;
			}

			if (::GetLastError() == ERROR_ALREADY_EXISTS)
			{
				UE_LOG(LogTemp, Warning, TEXT("[AssetAtlas.SingleInstance] duplicate_detected=true base=%s; exiting without starting a second workspace."), *CanonicalBaseDir);
				::CloseHandle(CreatedMutex);
				FPlatformMisc::RequestExit(true);
				return;
			}

			MutexHandle = CreatedMutex;
			UE_LOG(LogTemp, Display, TEXT("[AssetAtlas.SingleInstance] primary_lock_acquired=true base=%s"), *CanonicalBaseDir);
#endif
			FCoreDelegates::GetOnPostEngineInit().AddRaw(this, &FAssetAtlasDesktopModule::BindSlateActivationHandler);
			if (GEngine && FSlateApplication::IsInitialized()) BindSlateActivationHandler();
		}

		virtual void ShutdownModule() override
		{
			FCoreDelegates::GetOnPostEngineInit().RemoveAll(this);
			if (FSlateApplication::IsInitialized() && ActivationStateChangedHandle.IsValid())
			{
				FSlateApplication::Get().OnApplicationActivationStateChanged().Remove(ActivationStateChangedHandle);
				ActivationStateChangedHandle.Reset();
			}
			RestoreActiveFrameRate();
#if PLATFORM_WINDOWS
			if (MutexHandle)
			{
				::CloseHandle(static_cast<HANDLE>(MutexHandle));
				MutexHandle = nullptr;
			}
#endif
			FDefaultGameModuleImpl::ShutdownModule();
		}

	private:
#if WITH_DEV_AUTOMATION_TESTS
		friend class FAssetAtlasBackgroundFPSAutomationTest;
#endif

		void BindSlateActivationHandler()
		{
			if (!FSlateApplication::IsInitialized()) return;
			if (!ActivationStateChangedHandle.IsValid())
			{
				ActivationStateChangedHandle = FSlateApplication::Get().OnApplicationActivationStateChanged().AddRaw(this, &FAssetAtlasDesktopModule::OnApplicationActivationChanged);
				UE_LOG(LogTemp, Display, TEXT("[AssetAtlas.Performance] activation_handler_bound=true"));
			}
			FCoreDelegates::GetOnPostEngineInit().RemoveAll(this);
		}

		void OnApplicationActivationChanged(const bool bIsActive)
		{
			if (bIsActive) OnApplicationReactivated();
			else OnApplicationDeactivated();
		}

		void OnApplicationDeactivated()
		{
			if (bBackgroundFrameRateApplied || !GEngine) return;
			SavedActiveMaxFPS = GEngine->GetMaxFPS();
			const float RequestedLimit = CVarAssetAtlasBackgroundFPSLimit.GetValueOnGameThread();
			const float BackgroundLimit = FMath::Clamp(RequestedLimit, 1.0f, 30.0f);
			GEngine->SetMaxFPS(SavedActiveMaxFPS <= 0.0f ? BackgroundLimit : FMath::Min(SavedActiveMaxFPS, BackgroundLimit));
			bBackgroundFrameRateApplied = true;
			UE_LOG(LogTemp, Display, TEXT("[AssetAtlas.Performance] inactive=true max_fps=%.1f restore_fps=%.1f"), GEngine->GetMaxFPS(), SavedActiveMaxFPS);
		}

		void OnApplicationReactivated()
		{
			RestoreActiveFrameRate();
		}

		void RestoreActiveFrameRate()
		{
			if (!bBackgroundFrameRateApplied) return;
			if (GEngine) GEngine->SetMaxFPS(SavedActiveMaxFPS);
			bBackgroundFrameRateApplied = false;
			UE_LOG(LogTemp, Display, TEXT("[AssetAtlas.Performance] inactive=false max_fps_restored=%.1f"), SavedActiveMaxFPS);
		}

#if PLATFORM_WINDOWS
		HANDLE MutexHandle = nullptr;
#endif
		float SavedActiveMaxFPS = 0.0f;
		bool bBackgroundFrameRateApplied = false;
		FDelegateHandle ActivationStateChangedHandle;
	};

#if WITH_DEV_AUTOMATION_TESTS
	IMPLEMENT_SIMPLE_AUTOMATION_TEST(
		FAssetAtlasBackgroundFPSAutomationTest,
		"AssetAtlas.Performance.BackgroundFPSCallback",
		EAutomationTestFlags::ClientContext | EAutomationTestFlags::EngineFilter)

	bool FAssetAtlasBackgroundFPSAutomationTest::RunTest(const FString& Parameters)
	{
		(void)Parameters;
		if (!TestNotNull(TEXT("Game engine is available for the background FPS callback"), GEngine)) return false;
		if (!TestTrue(TEXT("Slate is initialized for the callback"), FSlateApplication::IsInitialized())) return false;

		FAssetAtlasDesktopModule* Module = FModuleManager::GetModulePtr<FAssetAtlasDesktopModule>(FName(TEXT("AssetAtlasDesktop")));
		if (!TestNotNull(TEXT("Asset Atlas game module is loaded"), Module)) return false;
		if (!TestTrue(TEXT("Slate activation handler is bound"), Module->ActivationStateChangedHandle.IsValid())) return false;

		struct FScopedMaxFPSRestore
		{
			float PreviousMaxFPS;
			~FScopedMaxFPSRestore()
			{
				if (GEngine) GEngine->SetMaxFPS(PreviousMaxFPS);
			}
		} RestoreMaxFPS{ GEngine->GetMaxFPS() };

		// Normalize any prior synthetic inactive state before testing this callback sequence.
		Module->OnApplicationActivationChanged(true);
		GEngine->SetMaxFPS(45.0f);
		Module->OnApplicationActivationChanged(false);
		const float InactiveMaxFPS = GEngine->GetMaxFPS();
		const bool bInactiveLimitPassed = TestEqual(TEXT("Inactive callback applies the default 12 FPS cap"), InactiveMaxFPS, 12.0f, 0.01f);

		Module->OnApplicationActivationChanged(false);
		const bool bDuplicateInactivePassed = TestEqual(TEXT("Repeated inactive callback keeps the applied cap"), GEngine->GetMaxFPS(), 12.0f, 0.01f);

		Module->OnApplicationActivationChanged(true);
		const float RestoredMaxFPS = GEngine->GetMaxFPS();
		const bool bRestorePassed = TestEqual(TEXT("Active callback restores the exact prior 45 FPS cap"), RestoredMaxFPS, 45.0f, 0.01f);

		UE_LOG(LogTemp, Display, TEXT("[AssetAtlas.PerformanceQA] synthetic_delegate_sequence=inactive_active inactive_fps=%.1f restored_fps=%.1f passed=%s"),
			InactiveMaxFPS, RestoredMaxFPS, (bInactiveLimitPassed && bDuplicateInactivePassed && bRestorePassed) ? TEXT("true") : TEXT("false"));
		return bInactiveLimitPassed && bDuplicateInactivePassed && bRestorePassed;
	}
#endif
}

IMPLEMENT_PRIMARY_GAME_MODULE(FAssetAtlasDesktopModule, AssetAtlasDesktop, "AssetAtlasDesktop");
