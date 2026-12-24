# Windows 로컬 InvestKitchen 연구 서비스

> 기존 Analyst/WSL 로컬 연구 서비스의 호환 연결 안내다. Windows 제품의 독립 사용은 [제품 웹](local-web-windows.ko.md) 및 [Desktop](../apps/desktop/README.md)을 따른다. 외부 연구 자료는 [버전 파일 계약](external-research-contract.md)으로 전달한다.

## 설치와 실행

Ubuntu WSL2에서 IPv4 루프백만 사용한다. Windows와 WSL에서 같은 주소를 사용하며 `localhost`, LAN 주소, 개발 화면 Origin은 차단한다. `18090`과 `8091`은 각 합성 화면 시험 전용이다. 이 프로필은 Linux 사용자 디렉터리의 쓰기 가능한 SQLite와 제품의 연구 HTTP 핸들러를 사용한다. 운영 HTTP MCP는 기존 HTTPS·OAuth 및 Secure 쿠키를 계속 사용한다. [운영 HTTP MCP](gemini-client-usage.ko.md)

PowerShell의 기존 터미널에서 `wsl.exe -d Ubuntu --cd /path/to/InvestKitchen`로 들어간다. Python 3.11 이상, `venv`와 Linux `pidfd`가 필요하다. 새 환경은 다음과 같이 설치한다. 기존 전용 환경에 같은 패키지가 설치되어 있으면 `pip check`부터 확인한다.

```bash
cd /path/to/InvestKitchen
umask 077
python3 -m venv "$HOME/.local/share/investkitchen-venv"
"$HOME/.local/share/investkitchen-venv/bin/python" -m pip install -e '.[dev]'
ik() { "$HOME/.local/share/investkitchen-venv/bin/python" -m protocol.v1.deployment.local_research "$@"; }
ik prepare
ik readiness
```

Ubuntu에서 `ensurepip`가 제공되지 않으면 해당 Python 버전의 Ubuntu venv 패키지를 설치한다. 시스템 패키지를 바꿀 수 없는 환경에서는 Ubuntu의 `python3-pip-whl` 패키지를 `apt-get download`로 사설 임시 디렉터리에 받고 `dpkg-deb -x`로 푼다. `python3 -m venv --without-pip`로 전용 환경을 만든 뒤, 압축을 푼 `pip-*.whl` 파일의 절대 경로를 `PYTHONPATH`에 한 번만 지정해 그 환경의 `python -m pip install --no-index <같은 wheel>`로 pip을 설치한다. 이후 전용 환경에서 위 프로젝트 패키지를 설치하고 `python -m pip check`를 실행한다. 전용 환경의 패키지 설치가 중단되면 같은 환경에서 pip 설치를 다시 실행한다.

`prepare`는 사용자 소유의 사설 디렉터리를 만든다. 기존 설정은 그대로 사용한다. Windows에서 기본 Ubuntu 프로필을 설정할 때는 Analyst 저장소의 `apps/desktop/LOCAL-INVESTKITCHEN.ko.md`을 연다. 별도 프로필을 수동으로 관리할 때는 승인 자료의 **연구·시장판 범위 ID**를 확인한 뒤 아래 명령을 로컬 WSL 터미널에서 실행한다.

```bash
ik setup --port 28090
# 승인된 SQLite 저장판을 연결할 경우 처음 password/start 전에 아래 자료 등록 절차를 수행한다.
ik password
ik start
ik readiness
```

`setup`은 로그인 이름과 범위 ID를 숨김 입력으로 받으며 기존 프로필에 재실행하면 해당 설정을 보존한다. `password`는 사용자 이름과 16~512자의 암호를 두 번 숨김 입력으로 받는다. 사용자 이름을 프롬프트에서 입력하면 이미 등록한 암호를 보존하며, 의도적으로 교체할 때는 `ik password --replace`를 사용한다. 자동 시험에는 암호를 출력하거나 인수에 넣지 않고 비공개 stdin으로 전달하는 `--password-stdin`을 사용한다. 암호는 scrypt 검증값으로 보관한다. 최초 기동 시 두 SQLite 저장소와 분석법 테이블을 준비한다. 기존 스크립트의 `init`은 설정이 이미 있으면 실패한다.

`readiness`는 사용자·자료 식별자가 없는 JSON을 출력한다. `status`는 기존 서비스 기동 확인 계약을 유지한다.

| 종료 코드 | `readiness` 상태 | 의미 |
|---|---|---|
| 0 | `ready` | 프로필과 로컬 로그인, 해당 프로필이 요구하는 자료가 준비됐고 실행 중이다. |
| 1 | `stopped` | 로그인은 등록됐고 서비스는 중지 중이다. 자료 등록 여부는 개별 필드에서 확인한다. |
| 2 | `error` | 설정, 상태, 응답에 오류가 있거나 자료 연결을 재개해야 한다. |
| 3 | `user_input_required` | 프로필 또는 암호가 아직 없거나, 실행 중인 기존 프로필에 필수 자료 연결이 남았다. |

`service`는 `running` 또는 `stopped`다. `login`, `editions`, `research`, `portfolio`는 각각 등록 여부를 반환한다. `research`는 승인 가설·분석법 자료가 이미 있는지 나타낸다. `materials_required`는 기존 자동 기동의 자료 요건을 적용할지 나타낸다. 마법사에서 만든 새 프로필은 선택한 승인 자료만 연결하며 빈 저장소에서도 신규 가설을 작성할 수 있다.

8090이 이미 사용 중이라면 예를 들어 **28090**을 설정할 수 있다. 필요한 포트가 Windows와 WSL에서 모두 비어 있는지 시작 전에 확인한다. 8090이 비어 있고 기존 설정으로 정상 동작하는 환경에서는 8090 기본값과 기존 `config/profile.json`을 그대로 사용할 수 있다. 유효한 포트는 1024~65535이며 합성 전용 8091과 18090을 제외한다.

Windows CLI 확인은 다음과 같다.

```powershell
curl.exe --noproxy "*" -fsS http://127.0.0.1:28090/healthz
wsl.exe -d Ubuntu --cd /path/to/InvestKitchen --exec sh -c 'exec "$HOME/.local/share/investkitchen-venv/bin/python" -m protocol.v1.deployment.local_research status'
```

건강 응답은 `status=ok`, `profile=local-research`, 현재 `port` 및 공개 `profile_id`를 담는다. `ik endpoint`의 JSON은 이 연결에 필요한 `port`, `profile_id`만 내보낸다. 새 프로필의 식별자는 `init`에서 생성하여 포트와 함께 `config/profile.json`에 기록한다. 기존 설정에 식별자가 없으면 `null`로 내보낸다. 내보낸 값을 Analyst 앱 로컬 데이터 디렉터리의 `investkitchen-endpoint.json`으로 설치한다. Windows 경로와 교체 예시는 Analyst의 `apps/desktop/LOCAL-INVESTKITCHEN.ko.md`에 있다.

`ik stop`은 이 프로필의 작업자에 종료 신호를 보내고 잠금이 풀릴 때까지 기다린다. `ik restart`는 종료한 뒤 같은 설정과 상태로 기동한다. `ik status`는 실행 중이면 0, 종료 상태면 1, 이상이면 2를 반환한다. `start`는 프로필 잠금과 포트 선점으로 중복 실행을 막는다. 포트 또는 프로필 식별자가 실행 중인 작업자와 설정 파일에서 다르면 `status`, `start`, `restart`가 오류를 돌려준다. 설정을 원래대로 복원하거나 의도한 변경이라면 `stop` 후 대상 포트가 비어 있는지 확인하고 `start`를 실행한다. 파일에 남은 이전 PID가 있어도 잠금이 풀렸으면 `start`를 다시 실행한다. 건강 확인이 실패하면 `run/service.log`를 확인한다. WSL 또는 PC가 다시 시작된 뒤에는 기본 Ubuntu 프로필을 준비한 Windows Analyst를 열거나 WSL에서 `ik start`를 실행한다. 평상시에는 기동 터미널에서 분리된다.

### Windows 시작과 재시도

기본 Ubuntu 프로필은 Analyst 마법사에서 로컬 사용자, 승인된 자료 범위, 계좌 읽기 및 선택한 수동 갱신 권한, 암호를 등록할 수 있다. 마법사가 Windows 루프백 응답을 확인하고 공개 연결 정보를 저장한다. 이후 앱이 열릴 때 일치하는 건강 응답은 재사용한다. 서비스가 중지돼 있으면 같은 식별자의 기본 Ubuntu 프로필을 검증하고 기동한다. 다른 WSL 루트를 사용하면 해당 루트를 수동으로 시작하고 `ik endpoint`의 공개 연결 정보를 사용한다.

`desktop-setup`은 로그인 전 앱에서만 호출하는 사설 프로세스 인터페이스다. 입력은 한 건의 JSON을 담은 stdin이며 HTTP에는 설정 경로가 없다. `status`는 기본 프로필과 등록 진행 상태를 읽는다. `inspect`는 사용자가 선택한 승인 백업 복사본에서 범위 또는 계좌만 읽는다. `preview`와 `apply`는 동일한 자료 유효성 검사와 검토 식별자를 사용한다. 적용 시 사전 백업을 만든 뒤 기존 자료 연결 절차에 따라 발행하고, 중단 시 `resume`으로 이어서 처리한다. `password`는 두 숨김 입력이 동일하고 정책에 맞을 때만 등록하며 기존 검증값을 보존한다. 사용자 이름·암호와 선택한 경로는 명령행 인수에 포함되지 않는다. 서비스 진단용 `readiness`는 개인 식별자 없이 유지된다.

Analyst가 호출하는 `desktop-start --port <포트> --profile-id <공개 식별자>`는 기존 제어 잠금을 확보한 뒤 프로필, 로그인 등록과 해당 프로필의 자료 요건을 검사한다. 종료 코드 0은 시작 완료, 2는 오류, 3은 초기화 미완료, 4는 WSL의 포트 점유, 5는 기동 시간 초과, 6은 프로필 불일치, 7은 기존 서비스 또는 동시 프로필 작업이다. `readiness`의 기존 오류 코드 2는 잠금 경합이면 `reason=busy`를 함께 반환한다. 7 또는 잠금 경합 시 앱은 건강 응답을 다시 확인한다. 사용자는 앱의 **연결 다시 확인**으로 재시도할 수 있다. 앱을 닫고 `ik stop`을 실행하면 해당 프로필만 중지한다. 자료 연결 도중 중단됐으면 서비스가 중지된 채로 마법사에서 재개하거나 `ik attach --resume`을 실행한다.

<a id="desktop-contract"></a>

## ② 데스크톱 연결

지원 URL은 **`http://127.0.0.1:<설정 포트>`**다. 예시 포트 28090에서는 `http://127.0.0.1:28090`이다. 로그인 페이지와 서버 검토 화면을 같은 서비스 Origin의 동일한 브라우저 또는 WebView 프로필에서 연다. 기존 앱 페이지가 다른 Origin이면 이 서비스에 웹 렌더러에서 직접 cross-origin 요청을 보내는 방식은 차단된다. 렌더러가 별도 Origin을 유지하는 앱은 네이티브 계층에서 로그인 WebView의 쿠키 저장소를 사용해 서비스 호출과 검토 화면을 같은 세션에 연결한다. 쿠키 문자열은 일반 앱 렌더러에 노출하지 않는다. 원격 NAS의 Bearer 토큰은 별도 계약이다.

| 요청 | 계약 |
|---|---|
| `GET /login` | 사용자에게 서버 로그인 폼을 표시한다. 정상 로그인은 `/login/complete`로 이동한다. |
| `POST /api/v1/local-session` | 네이티브 HTTP 클라이언트는 JSON `subject`, `password`를 보내 201과 세션 쿠키를 받는다. |
| `GET /api/v1/local-session` | 세션의 `subject`, `permissions`, `csrf`, `expires_at`, `absolute_expires_at`을 반환한다. 두 만료 시각은 Unix 초다. |
| `POST /api/v1/local-session/refresh` | 유효한 쿠키와 `X-CSRF-Token`으로 마지막 명시적 갱신부터 15분 유효 기간을 다시 확보한다. 최초 발급의 최대 8시간을 넘을 수 없다. 진행 중인 미리보기와 연결을 유지한다. |
| `POST /api/v1/local-session/logout` | 세션을 서버에서 철회하고 쿠키를 지운다. JSON 경로는 `X-CSRF-Token`으로 요청해 204를 받는다. 로그인 완료 페이지에는 서버 로그아웃 폼이 있다. |
| `GET /api/v1/market-editions/{edition_id}` | T29 고정 UUID 판을 기존 응답으로 읽는다. 목록에 표시할 판 ID는 기존 Analyst 목록·참조를 사용한다. |
| `GET /api/v1/research-theses` 또는 `/{thesis_id}` | T31 목록과 상세. 목록은 `subject_id`, `horizon`, `from`, `to`, `after`, `limit`을 지원한다. 상세에는 `version`, `as_of`, 허용된 `account_id`를 지정할 수 있다. |
| `POST /api/v1/research-theses/{thesis_id}/previews` | 기존 T31 형식의 `base_version`, `changes`, `selected_groups`와 `X-CSRF-Token`을 보낸다. 응답의 `review_path`를 동일한 로그인 세션에 연다. |
| `GET /api/v1/mentor-history` | `as_of`와 `subject_ref` 또는 `claim_id`를 보낸다. 사용자의 연구 범위에 있는 승인 Knowledge에서 읽는다. |
| `GET /api/v1/analysis-methods` 또는 `/{method_id}` | 연구 범위의 분석법 목록과 판본을 조회한다. |
| `POST /api/v1/analysis-methods/{method_id}/previews` | 기존 분석법 요청을 보내고 서버가 같은 범위의 멘토 원문과 대조한다. 응답의 `review_path`를 동일한 세션에 연다. |

모든 변경 요청에는 정확히 `Origin: http://127.0.0.1:<설정 포트>`가 필요하다. `Host` 역시 설정 포트를 포함한 루프백과 일치해야 한다. 로그인 쿠키 `investkitchen_local_session_<설정 포트>`는 host-only, `HttpOnly`, `SameSite=Strict`, `Path=/`다. 이 루프백 HTTP 프로필에서는 Secure 플래그를 설정하지 않는다. 브라우저 프로필을 다른 로컬 웹 서비스와 공유할 때도 쿠키는 호스트 단위로 전송될 수 있으므로, 데스크톱에서는 전용 WebView 프로필을 사용한다. 쿠키·암호·CSRF를 URL, 앱 설정, 호출 로그에 남기지 않는다. `401`이면 다시 로그인한다. 만료·로그아웃·암호 재등록 후에는 새 세션에서 미리보기를 다시 만든다.

미리보기에는 만료 시각이 있으며 정상 유효 시간은 최대 5분이다. 브라우저의 승인 버튼이 `action=approve`, `csrf`, `content_hash`를 해당 검토 URL로 보낸다. 미리보기만 받은 상태에서는 자료가 저장되지 않는다. 사용자가 검토 화면에서 승인한 뒤 정확한 판본 번호로 다시 읽는다. 응답을 잃으면 재조회하고, 기준판 또는 내용 해시 충돌로 409가 오면 다시 미리본다. 읽기 권한이 부족하면 403, 다른 범위의 판·가설·계좌·검토 주소는 404다.

기본 소유자는 T29 읽기, T31 본문 읽기·승인 저장, 멘토 읽기, 분석법 읽기·승인 저장을 부여받는다. 사용자·권한은 중지한 뒤 `config/profile.json`의 `grants`에서 관리한다. 다른 사용자를 추가할 때는 `subject`, `permissions`, 권한에 필요한 범위 ID를 기입하고 `ik password <subject>`를 실행한다. `market_edition.read`에는 `market_edition_scope_id`, `research_thesis.read`에는 `research_thesis_scope_id`가 필요하다. `research_thesis.account_write`는 명시한 `research_thesis_account_ids`에만 허용된다. 이 권한은 가설의 계좌별 맥락에 해당한다. [분석법·승인 예제](../protocol/v1/tests/test_analysis_methods.py)

<a id="manual-portfolio"></a>

## ③ 수동 계좌 갱신 준비

1. `ik stop` 후 승인된 오프라인 Portfolio 백업과 실제로 사용할 계좌 쌍을 확인한다. 아래 `ik attach`에 같은 시점의 체크포인트와 쓰기 저널을 지정한다. 첫 저장판이 필요한 경우 권한을 확인한 운영자가 승인된 로컬 자료로 기존 `portfolio_authority_cli seed`를 사용한다. [Portfolio 기준판 도구](../protocol/v1/deployment/portfolio_authority_cli.py)
2. `attach`의 `accounts`에 지정한 계좌 쌍에만 Portfolio 읽기를 부여한다. `update`가 `true`이면 그 계좌 쌍에 갱신 권한도 부여한다. 기존 Portfolio grant가 있으면 이미 승인된 동일한 계좌 목록과 갱신 권한을 입력한다. 기존 연구 범위, 암호 등록, 다른 사용자 권한은 보존한다. 권한을 부여받은 사용자는 다시 로그인한다.
3. `ik start`와 `ik status`를 실행하고 Windows에서 28090 건강 응답과 `ik endpoint`를 대조한다. 앱에서 로컬 사용자로 로그인한 뒤 **계좌 갱신**을 열어 계좌 이름, 등록한 보유·현금 값과 행별 관측 시각을 대조한다. 적용 전 표에서 전후값과 누락·충돌·선택 제외를 확인한다. 사용자가 복사본에서 변경 한 묶음을 승인하고 새로 로그인한 뒤 값을 재조회한다.

환경은 승인된 로컬 저장판과 수동 관측을 다룬다. 날짜만 입력한 자료는 날짜 정밀도를 유지한다. 시각을 입력하는 경우 앱은 KST로 해석한다. 같은 포트폴리오의 다른 저장판이 먼저 반영되면 새로 조회한 뒤 미리보기를 다시 만든다. 통신이 끊겨 적용 결과가 불명확하면 계좌를 먼저 다시 읽는다. 서비스 재시작은 미결 검토를 만료시키며 반영된 체크포인트를 보존한다. 승인 응답을 받은 경우 서버가 해당 체크포인트를 읽어 대조한 뒤 앱이 최신 상태를 한 번 더 조회한다. 프로필 백업·복구 시 계좌 저널 두 개도 같은 시점의 `state/` 백업으로 다룬다.

`GET /api/v1/manual-portfolios`는 허용된 계좌 쌍을 반환한다. `GET /api/v1/manual-portfolios/{portfolio}/{account}`는 그 계좌의 보유·현금과 기준판을 반환한다. 해당 계좌의 `POST .../previews`는 현재 기준판과 선택한 행을 기존 T24 계약으로 검토한다. `POST /portfolio-update-review/{review_id}`는 같은 로컬 쿠키·Origin·CSRF와 내용 해시가 있는 `approve` 또는 `cancel` 요청만 받는다. 승인 요청 하나로 기존 Portfolio 적용 함수와 저장판 확인을 수행한다. 중복 승인은 미리보기가 유지되는 동안 같은 접수증을 읽는다. 로컬 미리보기는 최대 5분 동안 유효하다. [기존 T24 관측 계약](manual-account-updates.md)

## 자료 등록과 복구

기본 프로필은 `~/.local/share/investkitchen`이다. 다른 프로필은 명령 앞에 `--root <WSL의 전용 경로>`를 붙인다. Linux 파일시스템에서 WSL 사용자 소유의 `0700` 디렉터리를 사용한다. `config/`와 `state/`는 Git 밖에 보관한다. `run/`은 잠금, PID, 로그만 보관한다.

- T29에는 **이미 접수한** 시장판 DB의 일관된 SQLite 백업을 준비한다. T31과 분석법에는 이미 승인한 연구 DB의 백업을 준비한다. 원본 서비스 또는 발행기가 쓰고 있다면 SQLite Backup API로 만든 백업을 사용한다. [시장판 수신 계약](preopen-market-edition-contract.ko.md)
- 이미 승인한 멘토 Knowledge는 쓰기가 멈춘 백업에서 대상 `state/knowledge/<research_thesis_scope_id>/knowledge-journal.jsonl`이 없을 때 복사한다. 범위마다 별도의 저널을 둔다. 원문만 있다면 기존 T25의 출처·화자·시각·인용 위치가 포함된 미리보기와 신뢰 승인으로 등록한다. 기존 승인 도구의 쓰기 루트를 해당 범위 디렉터리로 지정한다. `native_knowledge_cli preview`와 `apply`의 `--native-store-root`는 동일해야 하며, `apply`에는 별도 신뢰 승인 저장소, principal, grant, 해당 미리보기의 승인 증거가 필요하다. 다음에 조사할 가설은 T31에, 멘토 자료를 바탕으로 한 분석 절차는 분석법 미리보기와 승인으로 저장한다. [Knowledge 등록 CLI](../protocol/v1/deployment/native_knowledge_cli.py) · [기존 등록·정정 계약](gemini-confirmed-writes.ko.md)
- 파일 손상이나 잘못된 변경에서 복구할 때는 기존 프로필을 보존한 채 **새 루트**에서 중지 상태의 백업을 연다. `revoke-sessions`는 복구본에 들어 있던 이전 세션과 미결 검토를 철회한다. 승인된 판본은 보존한다. 파일 복사를 하는 동안 이 프로필을 대상으로 쓰는 발행·등록 작업도 중지한다.

### 승인 자료 선택과 적용

서비스와 별도 발행·등록 작업을 중지하고 `ik attach`를 실행한다. 숨김 프롬프트에 다음 형태의 JSON을 한 줄로 입력한다. 연결이 승인된 키만 포함한다. `portfolio.backup`은 오프라인 백업의 `state`에 해당하며 `portfolio-checkpoints/checkpoints.jsonl`과 `portfolio-journal/write-journal.jsonl`이 모두 있어야 한다. 쓰기 이력이 없는 백업은 같은 시점의 빈 저널을 포함한다. 두 SQLite 값은 개별 백업 파일의 절대 경로다. 파일을 준비하는 경우 WSL 사용자 소유 `0700` 디렉터리에서 `0600`으로 보관하고 `ik attach --stdin < "$selection"`을 사용한다.

```json
{"editions":"<승인 시장판 SQLite>","research":"<승인 연구 SQLite>","portfolio":{"backup":"<승인 Portfolio 백업의 state 경로>","subject":"<등록한 로컬 로그인 이름>","accounts":[{"portfolio_id":"<승인 ID>","account_id":"<승인 ID>"}],"update":false}}
```

`attach`는 이미 설정된 범위가 원본의 승인 판과 일치하는지 검사하고, 체크포인트가 같은 저널 접두부를 참조하는지와 선택한 계좌가 복원되는지 확인한다. 원본과 기존 목적지 자료를 보존한다. 새 프로필로 연결하는 연구 백업에서는 승인 자료를 유지하고 복사본의 이전 암호 검증값과 세션을 제거한다. 연구 암호와 SQLite 저장판을 함께 준비할 때는 먼저 연결한 뒤 로컬 암호를 등록한다. 기존 DB의 추가 자료는 기존 수신·승인 흐름으로 합친다.

범위가 다르다는 오류가 나면 원본의 승인 ID를 다시 확인한다. 아직 암호나 자료가 없는 초기 설정을 바꿔야 하면 기존 설정을 `ik backup`으로 보존하고, 새 사설 루트에서 `--root <새 루트> setup --port 28090`을 실행한다. 다른 루트를 선택하면 이후의 `attach`, `password`, `start`, `endpoint`에도 같은 루트를 지정한다.

검증에 성공하면 프로필의 사전 백업을 만든 뒤 연결한다. 적용 도중 중단되면 `ik readiness`가 오류를 보고한다. 서비스가 중지된 채로 `ik attach --resume`을 실행하면 이미 검증해 둔 복사본에서 이어서 적용한다. 사전 백업은 `backups/` 아래 출력된 이름으로 남는다.

### 백업과 복구

```bash
ik stop
umask 077
profile="$HOME/.local/share/investkitchen"
backup="$profile/backups/$(ik backup)"
restore="$(mktemp -d "$HOME/investkitchen-restored.XXXXXXXX")"
cp -a "$backup/config" "$backup/state" "$restore/"
ik --root "$restore" revoke-sessions
ik --root "$restore" start
ik --root "$restore" status
```

## 합성 검증 재현

WSL의 저장소 루트에서 실행한다. 합성 시험은 자체 임시 루트·무작위 루프백 포트·암호를 사용하며 실제 서비스 컨트롤러와 HTTP 프로세스를 종료한다.

```bash
export INVEST_TEST_ANALYST_SCRIPTS=/path/to/invest-analyst/skills/draft-hachangwan-premarket/scripts
export T09_ANALYST_ROOT=/path/to/invest-analyst
test -f "$INVEST_TEST_ANALYST_SCRIPTS/run_trading_materials.py"
py="$HOME/.local/share/investkitchen-venv/bin/python"
"$py" -m pytest -q protocol/v1/tests/test_local_research_desktop.py protocol/v1/tests/test_local_research_setup.py \
  protocol/v1/tests/test_local_research_service.py protocol/v1/tests/test_local_portfolio_http.py \
  protocol/v1/tests/test_t29_market_edition_http.py protocol/v1/tests/test_t31_research_thesis_http.py \
  protocol/v1/tests/test_t31_mcp.py protocol/v1/tests/test_mentor_history.py \
  protocol/v1/tests/test_analysis_methods.py protocol/v1/tests/test_research_dispatch.py
```

Windows 체크아웃의 CRLF 셸 스크립트가 섞이지 않도록 전체 회귀는 커밋 파일을 Linux 임시 디렉터리에 풀어 실행한다. 명시적으로 공유 권한을 만드는 진단 시험을 위해 회귀 프로세스에는 `umask 022`를 적용한다.

```bash
snapshot="$(mktemp -d)"
git archive HEAD | tar -xf - -C "$snapshot"
(cd "$snapshot" && umask 022 && "$py" -m pytest -q protocol/v1/tests deploy/synology/tests)
```

Synology 모의 구성 검사에 Linux Docker/Compose CLI가 필요하다. Ubuntu 24.04에서 Windows Docker 연동이 꺼져 있다면 격리한 CLI만 사용할 수 있다. 이미 Linux Docker Compose가 작동한다면 다음 준비는 생략한다.

```bash
cli="$(mktemp -d)"
(
  cd "$cli" || exit
  apt-get download docker.io docker-compose-v2 || exit
  for pkg in ./*.deb; do dpkg-deb -x "$pkg" extracted || exit; done
)
mkdir -p "$cli/bin" "$cli/config/cli-plugins"
ln -s "$cli/extracted/usr/libexec/docker/cli-plugins/docker-compose" "$cli/config/cli-plugins/docker-compose"
printf '#!/bin/sh\nexport DOCKER_CONFIG="%s/config"\nexec "%s/extracted/usr/bin/docker" "$@"\n' "$cli" "$cli" > "$cli/bin/docker"
chmod 700 "$cli/bin/docker"
export PATH="$cli/bin:$PATH"
docker compose version
```

패키징된 수신기 시험은 별도 이미지와 데몬 환경을 요구한다. Windows CLI 접속은 합성 프로필로 확인했다. 실제 사용자의 로그인, 원본 자료 등록, GUI 승인과 재조회는 ②의 인수에서 확인한다.
