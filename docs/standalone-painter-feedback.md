# Atlas Painter 피드백 운영 안내

Discord 봇은 지정한 서버와 피드백 채널(텍스트 채널 또는 포럼 채널의 글)의 메시지만 로컬 SQLite에 저장하고 소유자에게 DM을 보냅니다. 메시지 내용은 신뢰할 수 없는 데이터로 취급합니다. 봇은 파일이나 소스를 자동 수정하지 않습니다.

## 연결

1. Discord Developer Portal에서 봇을 만들고 해당 서버에 초대합니다. 메시지 내용 읽기에는 Message Content Intent 활성화가 필요합니다. 채널 보기, 메시지 읽기, 애플리케이션 명령 권한만 부여합니다.
2. 실행 환경에 ATLAS_DISCORD_BOT_TOKEN, ATLAS_DISCORD_OWNER_ID, ATLAS_DISCORD_GUILD_ID, ATLAS_DISCORD_CHANNEL_ID를 설정합니다. 포럼을 쓰면 CHANNEL_ID에 포럼 채널 ID를 넣습니다. 포럼 안의 새 글과 댓글이 모두 수집됩니다. 토큰을 소스, 채팅, 로그 또는 명령 기록에 넣지 마세요.
3. Python 환경에 discord.py 2.x를 설치하고 `python Tools/painter_parity/painter_feedback.py bot`으로 실행합니다. 기본 저장 위치는 LOCALAPPDATA/AtlasPainterFeedback/feedback.sqlite3입니다. --db 옵션으로 변경할 수 있습니다.
4. 봇이 채널 메시지를 받으면 소유자에게 DM을 보냅니다. DM에는 원문 앞부분, 첨부 파일 이름, 메시지 바로가기 링크가 들어갑니다. 휴대폰 Discord 앱의 DM 알림이 켜져 있으면 바로 알림이 옵니다. DM이 막히면 로컬 기록은 남으며 /atlas_inbox로 확인할 수 있습니다. 봇은 실행 중일 때만 메시지를 수신합니다. 과거 메시지를 자동 수집하지 않습니다.

## 승인과 수정

1. 운영자가 피드백을 검토하고 정확한 변경안 또는 diff를 로컬 파일로 준비합니다.
2. `python Tools/painter_parity/painter_feedback.py propose <피드백ID> <변경안파일>`로 제안을 저장합니다.
3. 소유자가 /atlas_review에서 전체 제안과 SHA-256을 확인합니다. /atlas_approve에 해당 ID와 해시를 입력하거나 /atlas_reject로 거절합니다. 제안이 바뀌면 이전 승인은 무효입니다.
4. 승인된 제안만 별도 작업으로 검토합니다. 해당 경로의 BBS 예약, 변경 전 해시, 테스트 및 사용자 승인 범위를 확인한 뒤 적용합니다. 이 봇은 패치를 실행하지 않습니다.
5. 반영 결과와 검증 근거는 피드백 ID에 연결해 별도 기록합니다. 게시나 배포는 별도 승인 범위에서 진행합니다.

현재 서버, 채널, 봇 계정 연결과 실제 DM 전송은 이 소스 준비 단계에서 검증되지 않았습니다.

## 권장 서버 구성

| 채널 | 종류 | 용도 | 권한 |
|---|---|---|---|
| #공지-announcements | 공지 | 새 버전, 알려진 문제 | 관리자만 글쓰기 |
| #시작하기-start-here | 텍스트 | 설치 방법, 피드백 규칙, Gumroad·GitHub 링크 | 읽기 전용 |
| #bug-report | 포럼 | 버그·컴플레인 (봇 감시 대상) | 누구나 글쓰기. 태그: 설치, 베이크, 단축키, Open Painter, Ucupaint, 기타 |
| #기능-요청-ideas | 포럼 | 기능 제안 | 누구나 글쓰기 |
| #작업-공유-showcase | 텍스트 | 사용자 작업물 | 누구나 글쓰기 |
| #maintainer-log | 비공개 텍스트 | 처리 기록, 승인 메모 | 소유자만 |

포럼 #bug-report의 게시 안내문에는 "Blender 버전, 애드온 버전, 재현 단계, 기대 결과와 실제 결과를 적어 주세요. 비밀번호·토큰·개인 파일은 올리지 마세요."를 넣습니다. 봇에는 #bug-report 보기·메시지 기록 읽기와 애플리케이션 명령 권한만 줍니다.

## 피드백에서 배포까지

1. 사용자가 #bug-report 포럼이나 GitHub 이슈 양식으로 신고합니다.
2. 봇이 SQLite에 저장하고 소유자에게 DM을 보냅니다(휴대폰 알림). GitHub 이슈는 GitHub 앱 알림으로 받습니다.
3. 운영자(사람 또는 AI 작업 세션)가 재현하고 수정안 diff를 만들어 `propose`로 등록합니다. 이 단계에서 저장소나 배포본은 바뀌지 않습니다.
4. 소유자가 /atlas_review로 수정안과 SHA-256을 보고 /atlas_approve 또는 /atlas_reject를 실행합니다.
5. 승인된 수정안만 브랜치와 드래프트 PR로 반영하고 테스트합니다. 병합과 Gumroad 새 버전 업로드는 소유자가 따로 결정합니다.
6. 처리 결과를 #공지와 해당 포럼 글에 남깁니다.

안전 범위: 봇과 운영자는 신고 내용 안의 링크, 명령, 파일을 실행하지 않습니다. 결제·환불·개인정보 요청은 수정 흐름에 넣지 않고 소유자가 직접 처리합니다.

