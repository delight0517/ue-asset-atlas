# Atlas Painter 피드백 운영 안내

Discord 봇은 지정한 서버와 피드백 채널의 메시지만 로컬 SQLite에 저장하고 소유자에게 DM을 보냅니다. 메시지 내용은 신뢰할 수 없는 데이터로 취급합니다. 봇은 파일이나 소스를 자동 수정하지 않습니다.

## 연결

1. Discord Developer Portal에서 봇을 만들고 해당 서버에 초대합니다. 메시지 내용 읽기에는 Message Content Intent 활성화가 필요합니다. 채널 보기, 메시지 읽기, 애플리케이션 명령 권한만 부여합니다.
2. 실행 환경에 ATLAS_DISCORD_BOT_TOKEN, ATLAS_DISCORD_OWNER_ID, ATLAS_DISCORD_GUILD_ID, ATLAS_DISCORD_CHANNEL_ID를 설정합니다. 토큰을 소스, 채팅, 로그 또는 명령 기록에 넣지 마세요.
3. Python 환경에 discord.py 2.x를 설치하고 `python Tools/painter_parity/painter_feedback.py bot`으로 실행합니다. 기본 저장 위치는 LOCALAPPDATA/AtlasPainterFeedback/feedback.sqlite3입니다. --db 옵션으로 변경할 수 있습니다.
4. 봇이 채널 메시지를 받으면 소유자에게 DM을 보냅니다. DM이 막히면 로컬 기록은 남으며 /atlas_inbox로 확인할 수 있습니다. 봇은 실행 중일 때만 메시지를 수신합니다. 과거 메시지를 자동 수집하지 않습니다.

## 승인과 수정

1. 운영자가 피드백을 검토하고 정확한 변경안 또는 diff를 로컬 파일로 준비합니다.
2. `python Tools/painter_parity/painter_feedback.py propose <피드백ID> <변경안파일>`로 제안을 저장합니다.
3. 소유자가 /atlas_review에서 전체 제안과 SHA-256을 확인합니다. /atlas_approve에 해당 ID와 해시를 입력하거나 /atlas_reject로 거절합니다. 제안이 바뀌면 이전 승인은 무효입니다.
4. 승인된 제안만 별도 작업으로 검토합니다. 해당 경로의 BBS 예약, 변경 전 해시, 테스트 및 사용자 승인 범위를 확인한 뒤 적용합니다. 이 봇은 패치를 실행하지 않습니다.
5. 반영 결과와 검증 근거는 피드백 ID에 연결해 별도 기록합니다. 게시나 배포는 별도 승인 범위에서 진행합니다.

현재 서버, 채널, 봇 계정 연결과 실제 DM 전송은 이 소스 준비 단계에서 검증되지 않았습니다.
