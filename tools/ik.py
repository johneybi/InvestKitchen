"""Low-noise, local web development checks. No tracker edits or Git writes."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / "dist" / "ik.json"
TRACKER = "docs/web-development-tracker.md"
WEB = "K:apps/web/"
SHARED = "K:packages/investkitchen-client/"
DESKTOP = "K:apps/desktop/"
V1 = "K:protocol/v1/"
SAMPLE = V1 + "deployment/local_web_sample.py"
API = V1 + "tests/test_local_web.py"
EDGE = V1 + "tests/local_web_headless.mjs"
READER = V1 + "runtime/market_edition_reader.py"
MARKET = ("WEB-01-03", "WEB-01-06")
KEEP = "장전 직접 조회는 최신 3판 · 장중 비교는 지정 2판 · 누락값 추정 금지"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def brief(s, n=180):
    s = " ".join(s.split())
    return s if len(s) <= n else s[:n-1] + "…"


def plain(s):
    return re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s).strip()


def questions(s):
    for group in re.findall(r"Q(\d{2}(?:[~·]\d{2})*)", s):
        for part in group.split("·"):
            ends = list(map(int, part.split("~")))
            for n in range(ends[0], ends[-1] + 1):
                yield f"Q{n:02}"


def task_docs_root():
    return ROOT.resolve()


def catalog(root):
    require((root / TRACKER).is_file(), "제품 작업 추적표를 확인하세요.")
    tasks = {}
    for line in (root / TRACKER).read_text(encoding="utf-8").splitlines():
        if line.startswith("| MONO-M"):
            cols = [c.strip() for c in line.strip("|").split("|")]
            match = re.fullmatch(r"(MONO-M[0-6]) (.+)", cols[0])
            require(match and len(cols) == 5 and match[1] not in tasks, "모노레포 추적표 확인")
            deps = [] if cols[1] == "—" else ["MONO-" + cols[1]]
            tasks[match[1]] = dict(title=match[2], owner="제품", status=cols[2],
                                  plan=["product-monorepo"], refs="제품 모노레포 전환",
                                  evidence=plain(cols[4]), deps=deps, goal=cols[3])
            continue
        if not line.startswith('| <a id="web-'):
            continue
        cols = [c.strip() for c in line.strip("|").split("|")]
        m = re.fullmatch(r'<a id="(web-\d\d-\d\d)"></a>(WEB-\d\d-\d\d) (.+)', cols[0])
        require(m and len(cols) == 8 and m[1].upper() == m[2] and m[2] not in tasks,
                "추적표 형식 또는 중복 ID 확인: " + brief(line, 60))
        deps = re.findall(r"#(web-\d\d-\d\d)\)", cols[4])
        require(cols[4] == "—" or deps, "선행 열 확인: " + m[2])
        tasks[m[2]] = dict(title=plain(m[3]), owner=cols[1], status=cols[6],
                           plan=re.findall(r"web-implementation-plan\.md#([\w-]+)", m[3]),
                           refs=plain(cols[2] + " " + cols[3]), evidence=plain(cols[7]),
                           deps=[d.upper() for d in deps], goal=plain(cols[5]))
    for key, t in tasks.items():
        require(t["plan"] and tasks.keys() >= set(t["deps"]), key + " 계획·선행 링크 확인")
    return tasks


def context(key, tasks, root):
    t = tasks[key]
    deps = " ".join(f"{d}={tasks[d]['status']}" for d in t["deps"])
    lines = [f"{key} {t['title']} | {t['owner']} · {t['status']}",
             "직접 선행 " + (deps or "없음"), "판정 " + t["goal"],
             "근거 " + t["refs"] + " · web-implementation-plan.md#" + " #".join(t["plan"])]
    if t["evidence"] != "미실시":
        lines.append("기록 " + brief(t["evidence"]))
    indirect = sorted({x for d in t["deps"] for x in tasks[d]["deps"]
                       if x not in t["deps"] and tasks[x]["status"] not in {"테스트 통과", "로컬 통과"}})
    if indirect:
        lines.append("한 단계 위 미완료(참고) " + " ".join(indirect))
    plan = (root / "docs/web-implementation-plan.md").read_text(encoding="utf-8")
    for anchor in t["plan"]:
        _, marker, tail = plan.partition(f'<a id="{anchor}">')
        require(marker, "계획 절 누락: " + anchor)
        section = tail.split('<a id="', 1)[0]
        parts = [plain(s) for s in section.splitlines()
                 if len(plain(s)) > 25 and not s.startswith(("#", "|", "[WEB-", "<"))]
        if parts:
            words = re.findall(r"\w{2,}", t["title"])
            excerpt = max(parts, key=lambda p: sum(w in p for w in words))
            lines.append("계획 " + brief(excerpt, 240))
    scenarios = (root / "docs/web-analysis-responses.md").read_text(encoding="utf-8")
    for q in dict.fromkeys(questions(t["goal"])):
        row = next((s for s in scenarios.splitlines() if s.startswith(f"| {q} |")), "")
        require(row, "시나리오 누락: " + q)
        lines.append(plain(row.strip("| ")))
    if key in MARKET:
        lines += ["진입 K:protocol/v1/runtime/market_edition_reader.py → " + SHARED +
                  "marketEdition.ts → " + WEB + "src/Edition.svelte",
                  "회귀 " + KEEP]
    return "\n".join(lines)


def scope(key):
    paths = ["K:" + TRACKER]
    if key in MARKET:
        paths += [WEB + "src/", WEB + "tests/", SHARED, SAMPLE, API, EDGE]
    if key == "WEB-01-03":
        paths += [READER, "K:docs/local-web-windows.ko.md"]
    return paths


def git(root, *args):
    p = subprocess.run(["git", "--no-optional-locks", *args], cwd=root, capture_output=True, env=os.environ.copy())
    require(not p.returncode, "Git: " + brief(p.stderr.decode(errors="replace")))
    return p.stdout.decode("utf-8").rstrip("\n")


def fingerprint(path):
    if path.is_symlink():
        return "link:" + os.readlink(path)
    if not path.is_file():
        return "-"
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def snapshot(root):
    require(Path(git(root, "rev-parse", "--show-toplevel")).resolve() == root.resolve(),
            f"저장소 루트 확인: {root}")
    dirty = {}
    for record in git(root, "status", "--porcelain=v2", "-z", "-uall", "--no-renames").split("\0"):
        if not record:
            continue
        require(record.startswith(("1 ", "? ")), "Git 충돌부터 확인")
        path = record[2:] if record[0] == "?" else record.split(" ", 8)[8]
        # Track pre-existing changes by metadata, never store user file contents.
        f = root / path
        stat = f.lstat() if os.path.lexists(f) else None
        dirty[path] = [record[:4], record.split(" ", 8)[7] if record[0] == "1" else "",
                       stat.st_mtime_ns if stat else None, stat.st_size if stat else None]
    return dict(branch=git(root, "branch", "--show-current"), head=git(root, "rev-parse", "HEAD"),
                path=str(root.resolve()), dirty=dirty)


def changes(roots, base, now, allowed):
    changed, issues = [], []
    for tag, root in roots.items():
        a, b = base[tag], now[tag]
        require((a["path"], a["branch"]) == (b["path"], b["branch"]),
                f"{tag} 작업공간 또는 브랜치 변경")
        before, after = a["dirty"], b["dirty"]
        committed = git(root, "diff", "--name-only", "--no-renames", "-z", a["head"], b["head"], "--")
        names = set(filter(None, committed.split("\0")))
        names.update(p for p in before.keys() | after.keys() if before.get(p) != after.get(p))
        for name in sorted(names):
            path = tag + ":" + name
            changed.append(path)
            if name in before:
                issues.append("기존 변경과 겹침 " + path)
            elif not any(path == s or (s.endswith("/") and path.startswith(s)) for s in allowed):
                issues.append("범위 밖 " + path)
    return changed, issues


def plan(roots, key, paths):
    """Fixed commands only. Never execute text from the tracker or a handoff."""
    k = roots["K"]
    npm = "npm.cmd" if os.name == "nt" else "npm"
    web, desktop = k / "apps/web", k / "apps/desktop"
    py = sys.executable
    src = [p for p in paths if not p.startswith("K:docs/")]
    unknown = [p for p in src if p not in (API, SAMPLE, EDGE, READER)
               and not p.startswith((WEB, SHARED, DESKTOP, V1))]
    require(not unknown, "자동 시험 미매핑: " + brief(" ".join(unknown)))
    full = not src and key in MARKET
    contract = any(p.startswith((V1 + "schemas/", V1 + "fixtures/", V1 + "transport/")) for p in src)
    api = full or any(p.startswith(V1) and p != EDGE for p in src)
    shared = full or contract or any(p.startswith((SHARED, WEB + "src/")) for p in src)
    if api:
        if contract:
            tests = [API[2:], "protocol/v1/tests/test_client_schema.py",
                     "protocol/v1/tests/test_write_contract.py", "protocol/v1/tests/test_remote_gateway_contract.py"]
        elif all(p in (API, SAMPLE, READER, EDGE) or not p.startswith(V1) for p in src):
            tests = [API[2:]]
        else:
            tests = ["protocol/v1/tests"]
        yield "api", k, [py, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", *tests]
    ui = shared or api or EDGE in src or any(p.startswith(WEB) for p in src)
    for name, cwd, needed in (("web", web, ui), ("desktop", desktop, shared or any(
            p.startswith(DESKTOP) for p in src))):
        if needed:
            tests = [npm, "test"] if name == "web" else ["node", "--test", "tests/local-investkitchen-client.test.mjs"]
            yield name, cwd, tests
            for action in ("check", "build"):
                yield name + "-" + action, cwd, [npm, "run", action]
    if ui:
        browser = str(k / "dist/windows-web-browser/node_modules/playwright-core/index.mjs")
        yield "edge", k, ["node", EDGE[2:], py, str(web / "dist"), browser]
        yield "stage1", k, ["node", "protocol/v1/tests/web_stage1_headless.mjs", py, str(web / "dist"), browser]


def summary(code, output):
    output = re.sub(r"\x1b\[[0-9;]*m", "", output)
    if code:
        lines = [s.strip() for s in output.splitlines() if s.strip()]
        relevant = [s for s in lines if re.search(
            r"FAILED|^E +|not ok |[Ee]rror|\.svelte:\d|\.mjs:\d|Timeout|expected|actual", s)]
        return f"FAIL({code}) " + brief(" | ".join((relevant or lines[-3:])[:5]), 350)
    count = re.search(r"(?:# pass |^)(\d+)(?: passed|\s*$)", output, re.M)
    if re.search(r"# skipped [1-9]|\b[1-9]\d* skipped|# pass 0\b", output):
        return "INCOMPLETE 건너뜀 또는 통과 0건"
    n = len(re.findall("^PASS ", output, re.M))
    return "PASS" + (f" {count[1]}" if count else f" {n}" if n else "")


def save(state):
    STATE.parent.mkdir(exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    tmp.replace(STATE)


def verify(jobs, state, signature):
    state["tested"], state["results"] = signature, []
    save(state)
    for label, cwd, cmd in jobs:
        start = time.monotonic()
        try:
            p = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               stdin=subprocess.DEVNULL, timeout=240, encoding="utf-8",
                               errors="replace", env={**os.environ, "PYTHONUTF8": "1", "NO_COLOR": "1"})
            result = summary(p.returncode, p.stdout)
            if result == "PASS" and label in {"edge", "stage1", "api", "web", "desktop"}:
                result = "INCOMPLETE 시험 결과 건수 확인 필요"
        except (OSError, subprocess.TimeoutExpired) as e:
            result = "BLOCK " + brief(str(e))
        print(f"{label} {result} ({time.monotonic()-start:.1f}s)", flush=True)
        state["results"].append(f"{label} {result if result.startswith('PASS') else result.split()[0]}")
        save(state)
        if not result.startswith("PASS"):
            print("재현", cwd, ">", subprocess.list2cmdline(cmd))
            return 1
    return 0


def signature(roots, paths, tasks, key):
    # Staging/committing unchanged code does not invalidate an earlier run.
    changes = [(p, fingerprint(roots[p[0]] / p[2:])) for p in paths if not p.startswith("K:docs/")]
    return hashlib.sha256(repr((tasks[key]["goal"], changes)).encode()).hexdigest()


def handoff(state, now, paths, issues, stamp, tasks, target):
    key = state["task"]
    t = tasks[target]
    results = state.get("results", [])
    evidence = " · ".join(results) or "미실시"
    if results and stamp != state.get("tested"):
        evidence = "변경 후 재검증 필요 (이전 " + evidence + ")"
    elif results and len(results) < state.get("expected", 0):
        evidence += " · 일부 미실행"
    print(f"{key} ({tasks[key]['status']}) → {target} {t['title']} ({t['status']})")
    print("기준", " / ".join(f"{tag} {r['path']} {r['branch']}@{r['head'][:8]} 미커밋 {len(r['dirty'])}"
                             for tag, r in now.items()))
    owned = [p for p in paths if p[2:] in now[p[0]]["dirty"]]
    print("변경", len(paths), "· 미커밋 차이", brief(" ".join(owned), 260) or "없음",
          "· 기존 변경 보존", f"· 점검 {len(issues)}건" if issues else "")
    print("판정", t["goal"], "·", t["refs"], "#" + " #".join(t["plan"]))
    if target in MARKET:
        print("보존", KEEP)
    print("이전 시험", evidence, "· 사용자 인수 별도")
    first = "check" if issues else f"context {target}"
    if target == key and not issues:
        first = "verify" if results and "PASS" not in results[-1] else first
    print("첫 행동 python tools/ik.py", first, "· 규칙·Git 대조 · 로컬 합성만",
          "· 인계 후 새 기준은 --restart" if target != key else "")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    c = subs.add_parser("context", help="추적표 요약 · --start 작업 기준 저장")
    c.add_argument("task", type=str.upper)
    group = c.add_mutually_exclusive_group()
    group.add_argument("--start", action="store_true")
    group.add_argument("--restart", action="store_true", help="현재 기준과 시험 기록 교체")
    c.add_argument("--allow", action="append", default=[], metavar="K:file|K:dir/")
    subs.add_parser("check", help="시작 시점 이후 범위·기존 수정 충돌 검사")
    subs.add_parser("verify", help="선택된 로컬 시험 실행").add_argument("--plan", action="store_true")
    subs.add_parser("handoff", help="인계 초안").add_argument("--next", type=str.upper)
    args = parser.parse_args(argv)
    roots = {"K": ROOT}
    docs = task_docs_root()
    tasks = catalog(docs)
    if args.action == "context":
        key = args.task
        require(key in tasks, "알 수 없는 작업: " + key)
        print(context(key, tasks, docs))
        if not (args.start or args.restart):
            require(not args.allow, "--allow는 시작할 때만 사용")
            return 0
        require(args.restart or not STATE.exists(), "기준 있음 · 이어서 check 또는 명시적 --restart")
        for path in args.allow:
            require(re.fullmatch(r"K:[\w./-]+", path) and ".." not in path and path[2] != "/",
                    "상대 경로만 허용: " + path)
        base = {tag: snapshot(r) for tag, r in roots.items()}
        allowed = scope(key) + args.allow
        save(dict(task=key, base=base, allowed=allowed))
        print("기준", " ".join(f"{tag}@{r['head'][:8]} 기존 {len(r['dirty'])}" for tag, r in base.items()))
        print("범위", " ".join(allowed))
        return 0

    require(STATE.exists(), "먼저 context WEB-xx-yy --start")
    state = json.loads(STATE.read_text(encoding="utf-8"))
    key = state["task"]
    require(set(state["base"]) == set(roots), "기존 두 저장소 기준은 --restart로 새 제품 기준을 저장하세요.")
    require(key in tasks, "기준 작업이 추적표에 없음")
    now = {tag: snapshot(r) for tag, r in roots.items()}
    paths, issues = changes(roots, state["base"], now, state["allowed"])
    for line in issues[:5]:
        print("주의", brief(line))
    if args.action == "handoff":
        target = args.next or key
        require(target in tasks, "다음 작업 ID 확인")
        stamp = None if issues else signature(roots, paths, tasks, key)
        handoff(state, now, paths, issues, stamp, tasks, target)
        return int(bool(issues))
    print(f"{key} 변경 {len(paths)} · 범위 경고 {len(issues)}", brief(" ".join(paths), 270))
    if issues or args.action == "check":
        return int(bool(issues))
    jobs = list(plan(roots, key, paths))
    require(jobs, "자동 시험 매핑 없음 · 수동 검증 필요")
    if args.plan:
        for label, cwd, cmd in jobs:
            print(label, cwd, ">", subprocess.list2cmdline(cmd))
        return 0
    state["expected"] = len(jobs)
    stamp = signature(roots, paths, tasks, key)
    if verify(jobs, state, stamp):
        return 1
    end = {tag: snapshot(r) for tag, r in roots.items()}
    final, conflicts = changes(roots, state["base"], end, state["allowed"])
    require(not conflicts and stamp == signature(roots, final, catalog(docs), key),
            "실행 중 변경 발견 · check 후 재검증")
    print("선택 시험 통과 · WEB 판정은 별도")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError) as error:
        sys.exit("ik: " + brief(str(error)))
