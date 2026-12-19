# InvestKitchen Git / GitHub Convention v1.1

이 문서는 InvestKitchen 저장소의 **사람과 코딩 에이전트가 함께 따르는 Git/GitHub 협업 기준**이다.

목표는 저장소를 보기 좋게 꾸미는 것이 아니라, 변경 이유와 범위가 추적되고 리뷰·검증·배포 상태가 구분되는 작업 기록을 만드는 것이다.

`AGENTS.md`의 제품 안전 경계와 `CONTRIBUTING.md`의 운영 절차가 이 문서보다 우선한다. 언어·프레임워크의 확립된 관례가 일반적인 이름 규칙과 충돌하면 생태계 관례를 우선하고 저장소 안에서 일관성을 유지한다.

## 용어

| 용어 | 의미 |
| --- | --- |
| Git workflow | 브랜치를 만들고 변경을 리뷰·병합하는 전체 흐름 |
| Branch naming convention | 브랜치 이름 규칙 |
| Commit convention | 커밋 제목과 단위 규칙 |
| Conventional Commits | `feat:`, `fix:` 같은 type 기반 커밋 메시지 규약 |
| PR convention | Pull Request 제목·본문·검증 기록 방식 |
| Naming convention | 코드·파일·디렉터리 식별자 이름 규칙 |
| Merge strategy | PR을 `main`에 합치는 방식 |
| Repository hygiene | README, ignore, editor 설정, CI 등 저장소 유지관리 품질 |

## 규칙 강도

### MUST

- `main`을 제품 기준 브랜치로 사용한다.
- 범위가 있는 작업은 짧게 유지되는 작업 브랜치에서 수행한다.
- 한 커밋은 한 가지 논리적 의도를 중심으로 묶는다.
- 새 커밋은 Conventional Commit 형식의 type을 사용한다.
- GitHub에 실제 계좌 정보, 거래·결정 원문, credential, secret, NAS 내부 경로, 원본 로그, private backup을 넣지 않는다.
- 공개된 과거 Git history를 단순 미관 개선 목적으로 다시 쓰지 않는다.
- 실행하지 않은 테스트·배포·운영 검증을 실행했다고 기록하지 않는다.
- 기존 protocol / API / persisted-data field name은 스타일 통일만을 이유로 바꾸지 않는다.

### SHOULD

- substantive change는 Issue → branch → PR → merge 흐름으로 진행한다.
- PR 제목도 Conventional Commit 형식을 사용한다.
- merge 후 작업 브랜치를 삭제한다.
- 서로 독립적인 변경은 서로 다른 commit으로 나눈다.
- 코드 변경에는 관련 테스트를 실행한다.
- `git diff --check`, `git status`, 실제 diff를 제출 전에 확인한다.
- `main`에는 PR merge와 직접 push 차단 Ruleset을 사용한다.
- 안정적으로 신뢰할 수 있는 CI만 required check로 지정한다.

### MAY

- 아주 작은 오타·문서 수정은 Issue 없이 PR만으로 기록할 수 있다.
- scope가 유용할 때만 commit scope를 사용한다.
- 릴리스가 의미 있는 시점부터 Semantic Versioning과 tag를 사용한다.
- 실험성 브랜치에는 정식 CI 전체를 적용하지 않아도 된다.

## Git workflow

기본 흐름은 GitHub Flow에 가까운 단순한 trunk 기반 방식이다.

```text
main
  └─ short-lived branch
       ├─ focused commits
       ├─ test / review
       └─ Pull Request
             └─ merge to main
```

`develop`을 상시 중간 브랜치로 두지 않는다. 별도의 release branch가 필요한 경우에는 실제 릴리스 운영상의 이유가 있을 때만 도입한다.

## Branch naming

형식:

```text
<type>/<optional-issue>-<short-kebab-topic>
```

권장 type:

```text
feat
fix
design
content
research
refactor
perf
docs
test
build
ci
chore
```

예:

```text
feat/123-native-monitor
design/dashboard-density
content/empty-state-copy
research/onboarding-ux
fix/portfolio-symbol-resolution
refactor/approval-boundary
docs/github-convention
ci/pull-request-tests
```

브랜치 설명 부분은 **lowercase kebab-case**를 사용한다.

피한다:

```text
feature/NewMonitor
fix_portfolio_bug
my-branch
final
test2
```

## Commit convention

기본 형식:

```text
<type>(<optional-scope>): <description>
```

scope가 필요 없으면 생략한다.

```text
feat: add native monitor read path
design(dashboard): improve information hierarchy
content(empty-state): clarify recovery guidance
research(onboarding): document usability findings
fix(portfolio): preserve canonical position identity
docs(repo): codify GitHub collaboration rules
test(protocol): cover unresolved security names
```

권장 type:

| Type | 사용 시점 |
| --- | --- |
| `feat` | 사용자 또는 시스템에 새로운 기능을 추가 |
| `fix` | 잘못된 동작을 수정 |
| `design` | 새 기능 추가나 버그 수정이 주목적이 아닌 UI/UX, 인터랙션, 시각 위계, 반응형, 디자인 시스템 표현 변경 |
| `content` | 제품 안에서 사용자가 읽는 UX writing, label, empty/error state copy, localization 같은 콘텐츠 변경 |
| `research` | 사용자 조사, usability finding, 설계 근거처럼 제품 판단에 쓰이는 연구 산출물 추가·수정 |
| `refactor` | 외부 동작을 의도적으로 바꾸지 않고 구조 개선 |
| `perf` | 성능 개선 |
| `docs` | 문서만 변경 |
| `test` | 테스트 추가·수정 |
| `build` | 패키징·빌드 시스템 변경 |
| `ci` | CI / GitHub Actions 변경 |
| `chore` | 위 범주에 속하지 않는 유지보수 |
| `style` | 코드 formatting처럼 제품/UI 의미 변화가 없는 코드 스타일 수정 |
| `revert` | 이전 변경을 되돌림 |

`style`은 **UI 스타일 변경을 뜻하지 않는다.** 시각·레이아웃·interaction 표현의 변경은 `design`, 새로운 제품 capability는 `feat`, 의도한 동작/접근성의 결함 수정은 `fix`를 사용한다.

### Design-aware intent rules

디자인 작업은 구현 작업의 부속물로 취급하지 않는다. type은 **어떤 직군이 작업했는지**가 아니라 **변경의 주된 목적이 무엇인지**를 나타낸다.

```text
feat(filters): add saved filter interaction
design(filters): improve filter hierarchy and selected states
fix(filters): restore selected state after refresh

design(ds): align spacing and radius tokens
design(table): add compact density treatment
content(alert): clarify destructive action copy
research(onboarding): add usability findings
fix(a11y): restore visible keyboard focus
```

판단 기준:

- **새로운 일을 할 수 있게 됨** → `feat`
- **원래 의도한 동작이 잘못되어 있었음** → `fix`
- **기능 범위는 같고 사용성·시각·interaction 품질을 개선함** → `design`
- **사용자-facing 문구의 의미·톤·정보를 개선함** → `content`
- **의사결정에 쓰이는 조사·검증 결과를 추가함** → `research`
- **코드 구조만 개선하고 제품 경험은 의도적으로 유지함** → `refactor`

Figma 산출물과 구현 코드가 같은 제품 변경을 함께 완성한다면 억지로 `design`과 `feat` 두 커밋으로 쪼개지 않는다. 하나의 논리적 변경이면 **주된 사용자 가치**를 type으로 선택하고, 필요하면 scope/body에서 디자인·구현 범위를 설명한다.

디자인 시스템도 같은 원칙을 적용한다.

- token, visual rule, component appearance/variant 정리 → `design(ds)`
- reusable component에 새로운 functional API/behavior 추가 → `feat(ds)`
- 깨진 component behavior나 접근성 회귀 수정 → `fix(ds)` 또는 `fix(a11y)`
- 구현 구조만 재조직 → `refactor(ds)`

`ui`, `ux`, `a11y`, `design-system`을 무조건 type으로 늘리기보다는 대부분 scope로 사용한다. 예: `design(ui)`, `design(onboarding)`, `fix(a11y)`, `design(ds)`.

### Atomic commit

Atomic commit은 **파일 하나당 커밋 하나**가 아니라 **논리적 변경 하나당 커밋 하나**라는 뜻이다.

좋음:

```text
feat(monitor): add Telegram delivery adapter
test(monitor): cover delivery retry behavior
docs(monitor): document production cutover
design(dashboard): reduce visual competition in summary cards
content(error): explain quote provider recovery
research(monitor): document notification usability findings
```

피함:

```text
update stuff
fix
final
misc changes
```

## Naming convention

InvestKitchen은 Python 중심 저장소이므로 Python 생태계 관례를 기본값으로 둔다.

| 대상 | 규칙 | 예 |
| --- | --- | --- |
| Python 변수 | `snake_case` | `portfolio_state` |
| Python 함수 / 메서드 | `snake_case` | `resolve_security_name()` |
| Python module | `snake_case.py` | `market_provider.py` |
| Python package directory | `snake_case/` | `market_data/` |
| Class / exception | `PascalCase` | `ApprovalVerifier` |
| 상수 | `UPPER_SNAKE_CASE` | `MAX_RETRY_COUNT` |
| 환경 변수 | `UPPER_SNAKE_CASE` | `TRADEMIND_DATA_ROOT` |
| Git branch topic | `kebab-case` | `feat/native-monitor` |
| 일반 문서 파일 | `kebab-case.md` | `github-convention.md` |
| conventional repository files | 관례 이름 유지 | `README.md`, `AGENTS.md` |

JSON/YAML key, MCP tool name, protocol field, persisted state key, environment variable, compatibility path처럼 외부 계약에 포함되는 이름은 현재 계약을 보존한다. 단순한 camelCase/snake_case 선호 때문에 바꾸지 않는다.

### Design artifact naming

디자인 산출물은 도구 이름보다 **제품 개념과 용도**가 드러나게 이름을 붙인다. Git에 실제 디자인 asset이나 prototype code가 포함되는 경우에만 적용한다.

| 대상 | 권장 | 예 |
| --- | --- | --- |
| 일반 asset | `kebab-case` | `empty-state-portfolio.svg` |
| icon asset | `kebab-case` | `icon-arrow-up.svg` |
| screenshot / reference image | `kebab-case` + 필요한 상태 | `dashboard-empty-state.png` |
| design token | 해당 구현 생태계 convention | `spacing_sm`, `--spacing-sm`, `spacingSm` 등 |
| prototype / exploration folder | `kebab-case` | `notification-prototype/` |

`final`, `final-2`, `new`, `latest`, `수정본`처럼 시간에 따라 의미가 사라지는 이름은 피한다. 버전 관리가 필요한 산출물은 Git history, tag, 또는 문서화된 version field를 사용한다.

## Pull Request convention

PR 제목은 가능하면 commit convention과 동일하게 작성한다.

```text
feat(monitor): add native Telegram notifications
fix(portfolio): repair canonical symbol mapping
```

PR 본문에는 최소한 다음을 남긴다.

- 관련 Issue 또는 Issue가 없는 이유
- 무엇을 왜 바꿨는지
- 실제로 실행한 검증과 결과
- 위험과 rollback 방법
- 배포 필요 여부
- 현재 상태: `planned`, `implemented`, `tested`, `user accepted`, `deployed`, `operationally verified`

UI 또는 사람이 확인해야 하는 변경은 필요할 때 screenshot이나 재현 절차를 추가하되 private 화면과 계좌 정보를 공개 PR에 넣지 않는다.

## Merge strategy

작은 PR과 명확한 변경 단위를 유지한다. 기본적으로 PR 단위를 하나의 reviewable change로 관리한다.

Squash merge를 사용할 경우 최종 commit subject를 Conventional Commit 형식으로 정리한다. 여러 commit을 보존할 이유가 분명한 변경은 merge/rebase 전략을 선택할 수 있으나, 단지 history를 보기 좋게 만들기 위한 재작성은 하지 않는다.

## Repository hygiene

저장소에는 다음을 유지한다.

- 프로젝트 목적과 실행 방법을 설명하는 `README.md`
- 기여 방식과 검증 방법을 설명하는 `CONTRIBUTING.md`
- 코딩 에이전트가 지켜야 할 불변 규칙을 담는 `AGENTS.md`
- `.gitignore`
- `.gitattributes`
- `.editorconfig`
- 필요한 경우 Issue / PR template
- 실제 신호가 있는 테스트와 CI

README나 자동화 파일을 단지 "전문적으로 보이게" 하기 위해 추가하지 않는다.

## Existing repository cleanup policy

기존 저장소를 정리할 때는 다음 순서를 사용한다.

1. read-only audit
2. `KEEP / FIX / OPTIONAL / DO NOT TOUCH` 분류
3. 사용자 또는 작업 범위에서 허용된 `FIX`만 현재 tree에 적용
4. 관련 검증 실행
5. 논리적 단위로 commit
6. 필요하면 PR

다음은 기본적으로 하지 않는다.

- 과거 commit 메시지 전체 재작성
- 공개된 SHA를 미관상 이유로 변경
- 모든 파일을 하나의 case 규칙으로 일괄 rename
- framework / protocol / compatibility convention을 generic naming rule로 덮어쓰기
- 실제 가치가 없는 lint / CI / template 추가

## 작업 검증과 Codex 활용

저장소의 현재 Git 상태, 연결된 worktree, 원격 기준과 작업 트리 변경을 먼저 확인한다. 필요한 변경은 별도 브랜치에서 검증하고, 실행한 검증과 결과를 기록한다.

## Versioning

- Convention version: `1.1.0` (현행 제품 저장소 복원)
- Established: `2026-10-05`
- 변경 시 이 문서와 `CONTRIBUTING.md`, `AGENTS.md`의 일관성을 함께 확인한다.
