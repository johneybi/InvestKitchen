// Windows CLI integration against a real Uvicorn process and an isolated browser.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { mkdtemp, realpath, rename, rm } from 'node:fs/promises';
import { createServer } from 'node:net';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { setTimeout as pause } from 'node:timers/promises';
import { pathToFileURL } from 'node:url';

const [pythonArg, distArg, playwrightArg] = process.argv.slice(2);
if (!pythonArg || !distArg || !playwrightArg) {
  throw new Error('Usage: node local_web_headless.mjs <python.exe> <web dist> <playwright-core index.mjs>');
}
const python = resolve(pythonArg);
const webDist = resolve(distArg);
const { chromium } = await import(pathToFileURL(resolve(playwrightArg)).href);
const password = randomBytes(24).toString('base64url');
const temp = await realpath(tmpdir());
const scratch = await mkdtemp(join(temp, 'investkitchen-headless-'));
const prefix = '10000000-0000-4000-8000-00000000000';
const date = '2026-11-20';
const revisedId = prefix + '2';
const errors = [];
let server;
let browser;

function run(args, input = '') {
  const child = spawn(python, args, { windowsHide: true, stdio: ['pipe', 'ignore', 'pipe'] });
  let output = '';
  child.stderr.setEncoding('utf8');
  child.stderr.on('data', (chunk) => { output += chunk; });
  child.stdin.end(input);
  const finished = new Promise((resolve, reject) => {
    child.on('error', reject);
    child.on('close', (status) => resolve({ status, output }));
  });
  return { child, finished };
}

async function bind() {
  const current = createServer();
  await new Promise((resolve, reject) => current.listen(0, '127.0.0.1', resolve).on('error', reject));
  return current;
}

async function closeListener(listener) {
  await new Promise((resolve, reject) => listener.close((error) => error ? reject(error) : resolve()));
}

async function stopServer() {
  if (server) {
    server.child.kill();
    await server.finished;
    server = undefined;
  }
}

const fixtureSetup = `
import json, sys
from pathlib import Path
from protocol.v1.deployment.local_web import default_grants, init_profile, profile_path
from protocol.v1.security.local_research_sessions import LocalResearchSessions, read_grants

root = profile_path(sys.argv[1])
password = sys.stdin.read()
init_profile(root, password, sample=True)
init_profile(root.parent / "empty", password)
manifest = root / "web-profile.json"
config = json.loads(manifest.read_text())
config["grants"] += [
    {"subject": "no-market", "permissions": ["knowledge.read"]},
    {**default_grants()[0], "subject": "other", "market_edition_scope_id": "elsewhere"},
]
manifest.write_text(json.dumps(config))
sessions = LocalResearchSessions(root / "web-sessions.sqlite", read_grants(config["grants"]))
for subject in ("no-market", "other"):
    sessions.set_password(subject, password)
assert not {"mcp", "jwt", "fcntl"} & sys.modules.keys()
`;

async function visible(locator) {
  await locator.first().waitFor({ state: 'visible' });
}

async function login(page, subject) {
  await visible(page.getByRole('heading', { name: '로컬 로그인' }));
  await page.getByLabel('사용자').fill(subject);
  await page.getByLabel('암호').fill(password);
  await page.getByRole('button', { name: '로그인', exact: true }).click();
}

async function day(page, value) {
  await page.getByLabel('거래일').fill(value);
}

try {
  const profile = join(scratch, 'sample');
  const prepared = await run(['-c', fixtureSetup, profile], password).finished;
  assert.equal(prepared.status, 0, prepared.output);

  const listener = await bind();
  const port = listener.address().port;
  const origin = 'http://127.0.0.1:' + port;
  const entry = origin + '/app/';
  const serve = (directory, at = port) => run(['-m', 'protocol.v1.deployment.local_web', 'serve',
    '--profile', directory, '--web-dist', webDist, '--port', String(at)]);
  try {
    const collision = await serve(profile).finished;
    assert.notEqual(collision.status, 0);
    assert.equal(listener.listening, true);
  } finally {
    await closeListener(listener);
  }
  async function start(directory) {
    server = serve(directory);
    let running = true;
    void server.finished.then(() => { running = false; });
    for (let attempt = 0; attempt < 70 && running; attempt += 1) {
      try {
        const response = await fetch(origin + '/healthz', { signal: AbortSignal.timeout(500) });
        if (response.ok && (await response.json()).profile === 'local-web') return;
      } catch {}
      await pause(100);
    }
    if (!running) throw new Error((await server.finished).output);
    throw new Error('Timed out waiting for local web health');
  }

  await start(join(scratch, 'empty'));
  browser = await chromium.launch({ channel: 'msedge', headless: true });
  const empty = await browser.newContext();
  const emptyPage = await empty.newPage();
  await emptyPage.goto(entry);
  await login(emptyPage, 'local');
  await day(emptyPage, date);
  await visible(emptyPage.getByText('선택한 거래일과 시점에 발행된 판이 없습니다.'));
  await empty.close();
  await stopServer();
  console.log('PASS Windows loopback bind, occupied port and empty profile');

  await start(profile);
  const rivalPort = await bind();
  try {
    const rival = await serve(profile, rivalPort.address().port).finished;
    assert.notEqual(rival.status, 0);
    assert.match(rival.output, /profile is already running/);
  } finally {
    await closeListener(rivalPort);
  }
  const context = await browser.newContext();
  const page = await context.newPage();
  page.on('pageerror', (error) => { errors.push(error.message); });
  const productApi = (path) => context.request.get(origin + path);
  const pinned = '#/today?date=' + date + '&phase=preopen&edition=' + revisedId + '&candidate=KRX%3A000002';
  await page.goto(entry + pinned);
  await login(page, 'wrong-user');
  await visible(page.getByText('사용자와 암호를 확인하세요.'));
  await login(page, 'local');
  await visible(page.getByRole('heading', { name: '합성종목 B 근거' }));
  await visible(page.getByText('제품 · 합성 시험 자료'));
  assert.equal((await productApi('/api/v1/market-editions/' + revisedId)).status(), 200);
  await page.getByRole('link', { name: '장전', exact: true }).click();
  await visible(page.getByRole('heading', { name: '장전 시장판 · 정정' }));
  await visible(page.getByText('자료 일부 미도착', { exact: false }));
  const search = page.getByRole('searchbox', { name: '통합 검색' });
  await search.fill('합성종목 B');
  await page.getByLabel('검색 결과').getByRole('link', { name: '합성종목 B' }).click();
  await visible(page.getByRole('heading', { name: '합성종목 B 근거' }));
  await page.getByRole('button', { name: '공급계약 정정' }).click();
  assert.equal(await page.evaluate(() => document.activeElement.id), 'source-s1');
  const source = page.getByRole('article', { name: '공급계약 정정' });
  assert.equal(await source.getByRole('link', { name: '원문 열기' }).getAttribute('href'),
    'https://example.org/disclosures/fixture-1');
  await page.getByRole('link', { name: '이 종목 AI 상담' }).click();
  await visible(page.getByRole('heading', { name: '종목 상담' }));
  await visible(page.getByText(revisedId, { exact: true }));
  await visible(page.getByText('합성종목 B · KRX:000002'));
  assert.equal(await page.getByRole('navigation', { name: '시장 시점' }).count(), 0);
  await page.reload();
  await visible(page.getByText('합성종목 B · KRX:000002'));
  await page.goBack();
  await visible(page.getByRole('heading', { name: '합성종목 B 근거' }));
  assert.equal(await page.getByRole('link', { name: /합성종목 B KRX/ }).getAttribute('aria-current'), 'true');
  await page.getByRole('link', { name: '이 판으로 장세 질문' }).click();
  await visible(page.getByRole('heading', { name: '장세 질문' }));
  await visible(page.getByText(revisedId, { exact: true }));
  await page.getByRole('link', { name: '문맥 해제' }).click();
  await visible(page.getByRole('heading', { name: '새 대화' }));
  assert.equal(await page.getByText(revisedId, { exact: true }).count(), 0);
  console.log('PASS product stored edition, source, candidate, chat context, reload and Back');

  await page.getByRole('link', { name: '오늘', exact: true }).click();
  await day(page, date);
  await visible(page.getByRole('heading', { name: '장중 시장판' }));
  await day(page, '2026-11-19');
  await visible(page.getByRole('heading', { name: '11월 19일 장전 시장판' }));
  await page.getByRole('link', { name: '마감', exact: true }).click();
  await visible(page.getByText('마감판 자료는 아직 제공되지 않습니다.'));
  const database = join(profile, 'editions.sqlite');
  const held = join(profile, 'editions.offline.sqlite');
  await rename(database, held);
  try {
    await page.goto(entry + pinned);
    await visible(page.getByText('저장판 조회가 지연되고 있습니다.', { exact: false }));
  } finally {
    await rename(held, database);
  }
  await page.getByRole('button', { name: '다시 조회' }).click();
  await visible(page.getByRole('heading', { name: '합성종목 B 근거' }));

  await stopServer();
  await page.getByRole('link', { name: '장전', exact: true }).click();
  await visible(page.getByText('로컬 서비스에 연결할 수 없습니다. 서버를 실행한 후 다시 시도하세요.'));
  await start(profile);
  await page.getByRole('button', { name: '다시 조회' }).click();
  await visible(page.getByRole('heading', { name: '장전 시장판 · 정정' }));
  await page.getByRole('link', { name: '설정', exact: true }).click();
  const refresh = page.waitForResponse((response) => response.url().endsWith('/local-session/refresh'));
  await page.getByRole('button', { name: '세션 갱신' }).click();
  assert.equal((await refresh).status(), 200);
  const secondTab = await context.newPage();
  await secondTab.goto(entry + pinned);
  await visible(secondTab.getByRole('heading', { name: '합성종목 B 근거' }));
  await page.getByRole('button', { name: '로그아웃', exact: true }).click();
  await visible(page.getByRole('heading', { name: '로컬 로그인' }));
  await visible(secondTab.getByRole('heading', { name: '로컬 로그인' }));
  assert.equal(await secondTab.getByText('합성종목 B', { exact: true }).count(), 0);
  await secondTab.close();
  await page.goBack();
  await visible(page.getByRole('heading', { name: '로컬 로그인' }));
  assert.equal(await page.getByText('합성종목 B', { exact: true }).count(), 0);
  assert.equal((await productApi('/api/v1/market-editions/' + revisedId)).status(), 401);
  console.log('PASS socket failure, restart, session refresh and logout across history and tabs');

  await page.goto(entry + pinned);
  await login(page, 'no-market');
  await visible(page.getByText('이 사용자에게 시장판 읽기 권한이 없습니다.'));
  assert.equal((await productApi('/api/v1/market-editions/' + revisedId)).status(), 403);
  await page.getByRole('link', { name: '설정', exact: true }).click();
  await page.getByRole('button', { name: '로그아웃', exact: true }).click();
  await visible(page.getByRole('heading', { name: '로컬 로그인' }));
  await page.goto(entry + pinned);
  await login(page, 'other');
  await visible(page.getByText('이 범위에서 저장판을 찾을 수 없습니다.'));
  assert.equal((await productApi('/api/v1/market-editions/' + revisedId)).status(), 404);
  assert.equal(await page.getByText('합성종목 B', { exact: true }).count(), 0);
  console.log('PASS unauthorized user, missing permission and different scope');

  const requested = [];
  page.on('request', (request) => { if (request.url().includes('/api/') || request.url().endsWith('/healthz')) requested.push(request.method()); });
  await page.goto(entry + '?mode=example');
  await visible(page.getByText('예시 · 합성 자료'));
  await page.getByRole('link', { name: /미래반도체/ }).click();
  await visible(page.getByRole('heading', { name: '미래반도체 근거' }));
  await page.getByRole('link', { name: '이 종목 AI 상담' }).click();
  await visible(page.getByText('미래반도체 · KRX:EX0002'));
  await page.goBack();
  await visible(page.getByRole('heading', { name: '미래반도체 근거' }));
  assert.deepEqual(requested, []);
  assert.deepEqual(errors, []);
  console.log('PASS example isolation and route restoration');
} finally {
  await browser?.close();
  await stopServer();
  if (dirname(await realpath(scratch)) === temp) await rm(scratch, { recursive: true, force: true });
}
