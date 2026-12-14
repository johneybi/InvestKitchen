# Windows에서 인베스트 키친 웹 열기

Windows PowerShell에서 Python 3.11과 Node.js 22를 사용한다. 새 프로필은 현재 사용자 전용 디렉터리에 만든다. 아래 예시는 검증된 저장 계약으로 합성 장전판 개정 1~3, 장중판 및 이전 거래일 판을 격리된 SQLite에 준비한다. 빈 프로필 시험에는 새 디렉터리 이름을 지정하고 `--sample`을 생략한다.

```powershell
Set-Location C:\path\to\invest-analyst\apps\web
npm.cmd ci
npm.cmd run build

Set-Location C:\path\to\InvestKitchen
py -3.11 -m venv dist\windows-web-venv
$WebPython = '.\dist\windows-web-venv\Scripts\python.exe'
& $WebPython -m pip install -r protocol/v1/deployment/requirements-local-web.txt

$WebProfile = Join-Path $env:LOCALAPPDATA 'InvestKitchen-Web-Comparison-Sample'
& $WebPython -m protocol.v1.deployment.local_web init --profile $WebProfile --sample
& $WebPython -m protocol.v1.deployment.local_web serve --profile $WebProfile --web-dist C:\path\to\invest-analyst\apps\web\dist
```

`init`에서 로컬 사용자 `local`의 16자 이상 암호를 두 번 입력한다. 프로필은 한 번 준비하고 이후에는 같은 프로필로 `serve`를 실행한다. 서버 콘솔에서 `Ctrl+C`로 종료한다. 포트가 사용 중이면 `serve`에 `--port 8766`을 붙이고 접속 주소의 포트도 바꾼다.

## 직접 확인

1. [제품 웹](http://127.0.0.1:8765/app/)을 열고 암호로 로그인한다. 상단에 **제품 · 합성 시험 자료**가 표시된다.
2. **오늘 → 거래일 2026-11-20 → 장중**을 선택한다. 장중 요약과 발행·저장소 수신 시각 아래 **장전 대비 변화**에서 기준 장전 개정 2의 요약과 ID를 확인한다. **장전** 메뉴의 최신판은 이후에 저장된 개정 3이다.
3. **종목별 순위 변화와 자료 공백**을 펼친다. **합성종목 B**의 장전 2위 → 장중 1위 및 선정 사유, **합성종목 A**의 거래대금 지연 문구와 공지 확인 시각을 확인한다.
4. B의 **장전 근거 열기 → 공급계약 정정**에서 개정 2의 원문 링크를 확인한다. 뒤로 가서 비교를 펼치고 B의 **장중 근거 열기 → 이 종목 AI 상담**을 누른다. 같은 장중 판 ID와 **합성종목 B · KRX:000002**를 확인하고, 뒤로 가서 장중 근거로 돌아간다.
5. **2026-11-19 → 최신**을 선택해 전날 장전판을 확인한다. **2026-11-18**에는 미발행, **마감**에는 자료 제공 상태가 표시된다.
6. **설정 → 세션 갱신 → 로그아웃**을 실행한다. 뒤로 가거나 같은 제품 창의 다른 탭을 확인하면 잠긴 상태로 돌아간다.

## 빈 프로필에서 처음 저장하기

- **오늘 → 첫 시장판 가져오기**에서 등록된 발행자의 서명 파일을 검토한다. 승인 뒤 **해당 거래일 최신판 열기**로 같은 날짜의 최신판을 보고 **발행 원문 읽기**로 원문을 확인한다. 미발행 거래일에는 거래일을 표시한다.
- **내 계좌**에서 처음 관측한 보유·현금 행을 입력하고 적용할 행을 골라 승인한다. 비워 둔 잔고는 미확인으로 남는다. 이후 기존 행을 갱신할 때 새 관측값과 선택 상태를 확인한다. 승인 응답을 잃으면 **저장 결과 확인**을 눌러 이미 저장된 결과를 조회한다.
- **지식**에 원문을 붙여넣고 인용할 구간을 지정한다. 원문을 승인한 뒤 **리서치**에서 출처를 고정한 가설을 승인한다. **새 판 작성**으로 두 번째 판을 저장하고 두 판의 주장·확인 조건·원문 좌표를 비교한다.
- 후보 상세나 통합 검색 결과에서 **관심에 추가**를 선택한다. 종목을 테마에 연결해 관리하고, 검색 결과에서 시장과 종목 식별자를 함께 확인한다.

신규 프로필은 첫 수동 계좌를 등록할 수 있는 범위를 로컬 초기화에서 부여한다. 기존 읽기 프로필은 기존 저장 위치에서 열 수 있다. 첫 쓰기 경로 시험에는 `--sample` 없이 새 프로필을 만든다.

발행자는 Ed25519 개인 키로 시장판 JSON의 정확한 바이트에 서명한다. `--scope`는 수신 프로필에 허용된 범위와 같아야 한다. 로컬 관리자는 앱을 종료한 상태에서 별도 경로로 확인한 공개 키를 등록한다. 공개 키 파일에는 32바이트 키를 64자리 소문자 16진수로 기록한다.

```powershell
& $WebPython -m protocol.v1.deployment.sign_market_edition --scope web-local --publisher '<발행자 ID>' --private-key '<발행자 PEM>' --edition '<시장판 JSON>' --out '<서명 파일 JSON>'
& $WebPython -m protocol.v1.deployment.local_web register-publisher --profile $WebProfile --scope web-local --publisher '<발행자 ID>' --public-key '<공개 키 파일>' --kind preopen
```

## 자동 검증

- Windows Python 네이티브 Uvicorn과 격리된 Edge 헤드리스에서 합성 장전 개정·이전 거래일·장중·고정 기준판·미발행·조회 지연, 후보 근거와 출처, 상담 문맥 및 브라우저 복귀를 시험한다. 빈 프로필, 충돌 포트, 프로필 중복 실행, 서버 단절·재연결, 로그인 실패·갱신·로그아웃·다른 읽기 범위를 포함한다.
- `npm.cmd run check`, `npm.cmd test`, `npm.cmd run build`는 `apps/web`에서 실행한다. 데스크톱은 `apps/desktop`에서 타입 검사·빌드와 `node --test tests/local-investkitchen-client.test.mjs`를 실행한다.
- [Python 계약 시험](../protocol/v1/tests/test_local_web.py)과 [브라우저 시험](../protocol/v1/tests/local_web_headless.mjs)을 재실행할 수 있다. 브라우저 시험에는 Playwright Core의 `index.mjs` 경로와 설치된 Microsoft Edge가 필요하다.

```powershell
& $WebPython -m pip install pytest httpx2
& $WebPython -m pytest -q protocol/v1/tests/test_local_web.py

npm.cmd install --prefix dist/windows-web-browser --no-save playwright-core
$PlaywrightEntry = '.\dist\windows-web-browser\node_modules\playwright-core\index.mjs'
node protocol/v1/tests/local_web_headless.mjs $WebPython C:\path\to\invest-analyst\apps\web\dist $PlaywrightEntry
node protocol/v1/tests/web_stage1_headless.mjs $WebPython C:\path\to\invest-analyst\apps\web\dist $PlaywrightEntry
```

웹 1 시험은 임시 프로필에서 합성 서명, 관심 목록, 수동 잔고, 직접 입력 원문과 가설 판본을 사용하고 외부 연결을 차단한다. 실제 자료 연결과 3~5일 사용자 인수는 별도다.

## 개발 하네스

InvestKitchen 루트에서 [ik](../tools/ik.py)를 실행한다. Windows에서는 `python tools/ik.py`를 `.\ik`로 줄여 쓸 수 있다. K는 이 저장소, A는 별도 Analyst 체크아웃이다. `$env:IK_ANALYST`에 해당 경로를 지정한다. 작업 추적표를 별도 사설 개발 체크아웃에 두는 경우 `$env:IK_TASK_DOCS_ROOT`에 승인된 로컬 체크아웃 루트를 지정한다.

```powershell
.\ik context WEB-01-06          # 읽기 전용 요약
.\ik context WEB-01-06 --start  # 수정 전 두 저장소의 기준 저장
.\ik check
.\ik verify --plan              # 실행할 명령만 확인
.\ik verify
.\ik handoff                    # 같은 작업 이어가기
```

- 선택한 로컬 문서 루트의 `docs/web-development-tracker.md` 한 행과 선행·계획·Q 사례를 읽는다. `handoff --next WEB-01-06`은 이전 작업의 시험과 다음 목표를 구분한다. 인계 후 새 작업은 `--start` 대신 `--restart`로 단일 로컬 기록(`dist/ik.json`)을 교체한다. 대화 생성·자료 전송·커밋·추적표 쓰기는 하지 않는다.
- WEB-01-03·06은 시장판 경로를 기본으로 잡는다. 나머지는 추적표 경로가 기본이다. 시작할 때만 `--allow A:apps/web/src/`처럼 파일이나 끝에 /가 있는 폴더를 추가할 수 있다. 범위는 점검용이다. 기존 변경과 겹치거나 범위를 벗어나면 검증을 보류한다. Git이 무시한 파일은 제외한다.
- 위의 Windows 시험 환경을 사용한다. 변경된 웹·공통 클라이언트·시장판 시험 경로에 따라 명령을 고른다. 시장판 작업의 소스 변경이 없으면 기존 회귀 전체를 실행한다. 미등록 경로는 수동 확인한다. 종료 코드 0은 해당 명령 성공이며 새 인수 조건 충족 여부는 별도로 판단한다. 도구 자체 시험은 `python -B -m unittest discover -s tools`로 실행한다.
