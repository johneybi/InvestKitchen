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
```

자동 시험은 합성 자료 기준이다. 실제 자료 연결과 사용자 인수는 미실시다. 리서치·계좌·지식 데이터, 모델 전송, 서명 발행 및 원격 배포는 후속 범위다.
