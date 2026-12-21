import { editionIdPattern, matchesEditionSelection } from './editionSelection';
import type { EditionQuery, EditionSelection } from './editionSelection';
import { isMarketEdition } from './marketEdition';
import type { MarketEdition } from './marketEdition';
import { isMentorHistory } from './mentorHistory';
import type { MentorHistoryPage, MentorHistoryQuery, MentorSource } from './mentorHistory';
import { isTranscriptExcerpt } from './whisperExcerpt';
import type { TranscriptExcerpt, TranscriptQuery } from './whisperExcerpt';
import { isApproval, isId, isObject, isPreview, isThesisEdition, isThesisList } from './researchThesis';
import type { SearchFilters, ThesisApproval, ThesisEdition, ThesisList, ThesisPreview, ThesisProposal } from './researchThesis';

import { isMethod, isMethodList, isMethodPreview, isMethodReceipt } from './analysisMethods';
import type { MethodEdition, MethodList, MethodPreview, MethodProposal, MethodReceipt } from './analysisMethods';
import { accountPath, isAccountList, isAccountState, isTarget, matchesPreview, matchesReceipt, targetKey } from './manualPortfolio';
import type { AccountState, AccountTarget, PortfolioPreview, PortfolioProposal, PortfolioReceipt, PortfolioReview } from './manualPortfolio';

export type InvestKitchenProfile = 'product' | 'fixture';
export type SessionOperation = 'status' | 'login' | 'refresh' | 'logout';
export type SessionCredentials = { subject: string; password: string };
export type SelectedReview = { review_id: string; content_hash: string };
export type InvestKitchenSession = {
  subject: string;
  permissions: string[];
  expires_at: number;
  absolute_expires_at: number;
};

export interface ApiTransport {
  profile?: InvestKitchenProfile;
  localSession?(operation: SessionOperation, credentials: SessionCredentials | undefined, signal: AbortSignal): Promise<Response>;
  get(path: string, options: { headers: Record<string, string>; signal: AbortSignal }): Promise<Response>;
  postLocal?(path: string, data: unknown, signal: AbortSignal): Promise<Response>;
  previewThesis?(id: string, proposal: ThesisProposal, token: string, signal: AbortSignal): Promise<Response>;
  previewMethod?(id: string, proposal: MethodProposal, token: string, signal: AbortSignal): Promise<Response>;
  previewPortfolio?(target: AccountTarget, proposal: PortfolioProposal, signal: AbortSignal): Promise<Response>;
  decidePortfolio?(review: SelectedReview, cancel: boolean, signal: AbortSignal): Promise<Response>;
  approveReview?(review: SelectedReview, signal: AbortSignal): Promise<Response>;
  clearReview?(): Promise<void>;
  runReview?(action: ReviewAction, input: string, context: ReviewContext | undefined, signal: AbortSignal): Promise<string>;
  saveReview?(input: string, signal: AbortSignal): Promise<string>;
}

export type ReviewAction = 'run' | 'standard' | 'deep' | 'replay';
export type ReviewContext = { thesis: { thesis: ThesisEdition['thesis'] } | null; methods: MethodEdition[] };

export type ApiFailure =
  | { kind: 'login-required' | 'forbidden' | 'not-found' | 'invalid-request' | 'review-expired' | 'immutable-evidence' }
  | { kind: 'observation-too-old' }
  | { kind: 'conflict'; currentVersion?: number }
  | { kind: 'api-error'; status?: number };
export type ApiResult<T> = { kind: 'ready'; data: T } | ApiFailure;
export type ApiClient = ReturnType<typeof createApiClient>;

export type EditionResult =
  | { kind: 'ready'; edition: MarketEdition }
  | { kind: 'login-required' | 'forbidden' | 'unavailable-edition' | 'invalid-id' }
  | { kind: 'api-error'; status?: number };

const researchPath = '/api/v1/research-theses';
const methodsPath = '/api/v1/analysis-methods';

function readHeaders(token: string): Record<string, string> {
  return { Accept: 'application/json', ...(token.trim() && { Authorization: `Bearer ${token.trim()}` }) };
}

function isSession(data: unknown): data is InvestKitchenSession {
  return isObject(data) && typeof data.subject === 'string' && data.subject.length > 0 &&
    Array.from(data.subject).length <= 128 && Array.isArray(data.permissions) &&
    data.permissions.every((entry) => typeof entry === 'string') &&
    typeof data.expires_at === 'number' && Number.isSafeInteger(data.expires_at) &&
    typeof data.absolute_expires_at === 'number' && Number.isSafeInteger(data.absolute_expires_at) &&
    data.expires_at <= data.absolute_expires_at && !('csrf' in data);
}

export async function request<T>(send: () => Promise<Response>, check: (data: unknown) => data is T): Promise<ApiResult<T>> {
  try {
    const response = await send();
    if (response.ok) {
      const data: unknown = await response.json();
      return check(data) ? { kind: 'ready', data } : { kind: 'api-error' };
    }
    if (response.status === 409) {
      const data: unknown = await response.json();
      if (isObject(data) && data.error === 'immutable_evidence') return { kind: 'immutable-evidence' };
      if (isObject(data) && data.error === 'checkpoint_effective_at_not_increasing') return { kind: 'observation-too-old' };
      return {
        kind: 'conflict',
        currentVersion: isObject(data) && typeof data.current_version === 'number' && Number.isSafeInteger(data.current_version)
          ? data.current_version : undefined,
      };
    }
    void response.body?.cancel().catch(() => {});
    switch (response.status) {
      case 400:
      case 413:
      case 415: return { kind: 'invalid-request' };
      case 401: return { kind: 'login-required' };
      case 403: return { kind: 'forbidden' };
      case 404: return { kind: 'not-found' };
      case 410: return { kind: 'review-expired' };
      default: return { kind: 'api-error', status: response.status };
    }
  } catch {
    return { kind: 'api-error' };
  }
}

function withQuery(path: string, params: object) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== '') query.set(key, String(value));
  }
  return query.size ? `${path}?${query}` : path;
}

export function createApiClient(transport: ApiTransport) {
  const profile = transport.profile ?? 'fixture';
  const fixtureToken = (token: string) => profile === 'fixture' ? token.trim() : '';
  const listeners = new Set<() => void>();
  const observe = async (response: Promise<Response>, signal: AbortSignal) => {
    const result = await response;
    if (profile === 'product' && !signal.aborted && result.status === 401) {
      listeners.forEach((listener) => listener());
    }
    return result;
  };
  const get = (path: string, token: string, signal: AbortSignal) => observe(
    transport.get(path, { headers: readHeaders(fixtureToken(token)), signal }), signal,
  );

  return {
    profile,
    localRead<T>(path: string, check: (data: unknown) => data is T, signal: AbortSignal) {
      return request(() => get(path, '', signal), check);
    },
    localWrite<T>(path: string, data: unknown, check: (data: unknown) => data is T, signal: AbortSignal) {
      const post = transport.postLocal?.bind(transport);
      return request(() => post ? observe(post(path, data, signal), signal) : Promise.reject('local_write_unavailable'), check);
    },
    health(signal: AbortSignal): Promise<ApiResult<{ status: 'ok'; profile: 'local-web'; port: number; sample: boolean }>> {
      return request(() => get('/healthz', '', signal),
        (data): data is { status: 'ok'; profile: 'local-web'; port: number; sample: boolean } =>
          isObject(data) && data.status === 'ok' && data.profile === 'local-web' &&
          typeof data.port === 'number' && Number.isInteger(data.port) && data.port >= 1024 &&
          data.port <= 65535 && typeof data.sample === 'boolean');
    },
    onSessionLost(listener: () => void) {
      listeners.add(listener);
      return () => { listeners.delete(listener); };
    },
    session(operation: Exclude<SessionOperation, 'logout'>, signal: AbortSignal, credentials?: SessionCredentials) {
      return request(() => transport.localSession?.(operation, credentials, signal) ??
        Promise.reject(new Error('InvestKitchen session unavailable')), isSession);
    },
    async logout(signal: AbortSignal): Promise<ApiResult<null>> {
      const result = await request(async () => {
        const response = await transport.localSession?.('logout', undefined, signal);
        if (!response) throw new Error('InvestKitchen session unavailable');
        return response.status === 204 ? new Response('null') : response;
      }, (data): data is null => data === null);
      return result.kind === 'login-required' ? { kind: 'ready', data: null } : result;
    },
    runReview(action: ReviewAction, input: string, context: ReviewContext | undefined, signal: AbortSignal) {
      return transport.runReview?.(action, input, context, signal) ?? Promise.reject('runner_unavailable');
    },
    saveReview(input: string, signal: AbortSignal) {
      return transport.saveReview?.(input, signal) ?? Promise.reject('save_failure');
    },
    listManualAccounts(signal: AbortSignal) {
      return request(() => get('/api/v1/manual-portfolios', '', signal), isAccountList);
    },
    getManualAccount(target: AccountTarget, signal: AbortSignal): Promise<ApiResult<AccountState>> {
      if (!isTarget(target)) return Promise.resolve({ kind: 'invalid-request' });
      const check = (value: unknown): value is AccountState =>
        isAccountState(value) && targetKey(value) === targetKey(target);
      return request(() => get(accountPath(target), '', signal), check);
    },
    previewPortfolio(target: AccountTarget, proposal: PortfolioProposal, signal: AbortSignal) {
      const preview = transport.previewPortfolio?.bind(transport);
      if (!isTarget(target) || !preview) return Promise.resolve<ApiResult<PortfolioPreview>>({ kind: 'invalid-request' });
      return request(() => observe(preview(target, proposal, signal), signal),
        (value): value is PortfolioPreview => matchesPreview(value, target, proposal));
    },
    approvePortfolio(review: PortfolioReview, signal: AbortSignal) {
      const { review_id, content_hash } = review;
      const decide = transport.decidePortfolio?.bind(transport);
      return decide ? request(() => observe(decide({ review_id, content_hash }, false, signal), signal),
        (value): value is PortfolioReceipt => matchesReceipt(value, review)) :
        Promise.resolve<ApiResult<PortfolioReceipt>>({ kind: 'api-error' });
    },
    async cancelPortfolio(review: PortfolioReview, signal: AbortSignal) {
      const { review_id, content_hash } = review;
      try {
        await transport.decidePortfolio?.({ review_id, content_hash }, true, signal);
      } catch {
        // The transport drops the pending review before sending cancellation.
      }
    },
    searchMentorHistory(filters: MentorHistoryQuery, token: string, signal: AbortSignal): Promise<ApiResult<MentorHistoryPage>> {
      const check = (data: unknown): data is MentorHistoryPage => isMentorHistory(data) && data.as_of === filters.as_of &&
        (filters.claim_id === undefined || data.items.every((event) => event.claim_id === filters.claim_id));
      return request(() => get(withQuery('/api/v1/mentor-history', filters), token, signal), check);
    },
    getTranscriptExcerpt(filters: TranscriptQuery, source: MentorSource, token: string,
      signal: AbortSignal): Promise<ApiResult<TranscriptExcerpt>> {
      const pin = source.transcript_ref?.split('/');
      if (!pin || (filters.edition_id !== undefined && !editionIdPattern.test(filters.edition_id))) {
        return Promise.resolve({ kind: 'invalid-request' });
      }
      const [run, utterance, sha256] = pin.slice(-3);
      const check = (data: unknown): data is TranscriptExcerpt =>
        isTranscriptExcerpt(data) && data.as_of === filters.as_of && data.claim_id === filters.claim_id &&
        data.source_claim_id === source.claim_id && data.knowledge_version_id === source.version_id &&
        data.quote === source.excerpt && data.edition.run_id === run && data.edition.utterance_id === utterance &&
        data.snapshot_sha256 === sha256 &&
        (filters.edition_id === undefined ? data.t07 === null : data.t07?.edition_id === filters.edition_id);
      return request(() => get(withQuery('/api/v1/mentor-history/transcript', filters), token, signal), check);
    },
    listMethods(filters: { as_of?: string; after?: string }, token: string, signal: AbortSignal): Promise<ApiResult<MethodList>> {
      return request(() => get(withQuery(methodsPath, filters), token, signal), isMethodList);
    },
    getMethod(id: string, version: number | undefined, token: string, signal: AbortSignal): Promise<ApiResult<MethodEdition>> {
      if (!isId(id)) return Promise.resolve({ kind: 'invalid-request' });
      const check = (data: unknown): data is MethodEdition => isMethod(data) && data.method_id === id &&
        (version === undefined || data.version === version);
      return request(() => get(withQuery(methodsPath + '/' + encodeURIComponent(id), { version }), token, signal), check);
    },
    previewMethod(id: string, proposal: MethodProposal, token: string, signal: AbortSignal): Promise<ApiResult<MethodPreview>> {
      if (!isId(id)) return Promise.resolve({ kind: 'invalid-request' });
      const check = (data: unknown): data is MethodPreview => isMethodPreview(data) && data.method_id === id &&
        data.base_version === proposal.base_version && data.proposed.action === proposal.action;
      const preview = transport.previewMethod?.bind(transport);
      return preview ? request(() => observe(preview(id, proposal, fixtureToken(token), signal), signal), check) :
        Promise.resolve({ kind: 'api-error' });
    },
    approveMethod(preview: MethodPreview, signal: AbortSignal): Promise<ApiResult<MethodReceipt>> {
      const { review_id, content_hash } = preview;
      const check = (data: unknown): data is MethodReceipt => isMethodReceipt(data) &&
        data.method_id === preview.method_id && data.version === preview.base_version + 1;
      const approve = transport.approveReview?.bind(transport);
      return approve ? request(() => observe(approve({ review_id, content_hash }, signal), signal), check) :
        Promise.resolve({ kind: 'api-error' });
    },
    searchTheses(filters: SearchFilters, token: string, signal: AbortSignal): Promise<ApiResult<ThesisList>> {
      return request(() => get(withQuery(researchPath, filters), token, signal), isThesisList);
    },
    getThesis(id: string, params: { version?: number; as_of?: string; account_id?: string },
      token: string, signal: AbortSignal): Promise<ApiResult<ThesisEdition>> {
      if (!isId(id)) return Promise.resolve({ kind: 'invalid-request' });
      const check = (data: unknown): data is ThesisEdition => isThesisEdition(data) && data.thesis.thesis_id === id &&
        (params.version === undefined || data.thesis.version === params.version) &&
        (params.account_id === undefined ? data.account_context === undefined :
          data.account_context === null || data.account_context?.account_id === params.account_id);
      return request(() => get(withQuery(`${researchPath}/${encodeURIComponent(id)}`, params), token, signal), check);
    },
    previewThesis(id: string, proposal: ThesisProposal, token: string, signal: AbortSignal): Promise<ApiResult<ThesisPreview>> {
      if (!isId(id)) return Promise.resolve({ kind: 'invalid-request' });
      const expected = new Set(proposal.selected_groups);
      const check = (data: unknown): data is ThesisPreview => isPreview(data) && data.thesis_id === id &&
        data.base_version === proposal.base_version && data.selected_groups.length === expected.size &&
        data.selected_groups.every((group) => expected.has(group)) &&
        data.deferred_groups.length === Object.keys(proposal.changes).length - expected.size &&
        data.deferred_groups.every((group) => group in proposal.changes && !expected.has(group)) &&
        (!data.changes.account_context ||
          data.changes.account_context.after.account_id === proposal.changes.account_context?.account_id);
      const preview = transport.previewThesis?.bind(transport);
      return preview ? request(() => observe(preview(id, proposal, fixtureToken(token), signal), signal), check) :
        Promise.resolve({ kind: 'api-error' });
    },
    approveThesis(preview: ThesisPreview, signal: AbortSignal): Promise<ApiResult<ThesisApproval>> {
      const { review_id, content_hash } = preview;
      const check = (data: unknown): data is ThesisApproval => isApproval(data) && data.thesis_id === preview.thesis_id &&
        data.version === preview.base_version + Number(preview.selected_groups.includes('thesis')) &&
        data.selected_groups.join() === preview.selected_groups.join() &&
        data.deferred_groups.join() === preview.deferred_groups.join();
      const approve = transport.approveReview?.bind(transport);
      return approve ? request(() => observe(approve({ review_id, content_hash }, signal), signal), check) :
        Promise.resolve({ kind: 'api-error' });
    },
    clearReview() {
      void transport.clearReview?.().catch(() => {});
    },
    findEdition(filters: EditionQuery, signal: AbortSignal): Promise<ApiResult<EditionSelection>> {
      const check = (value: unknown): value is EditionSelection => matchesEditionSelection(value, filters);
      return request(() => get(withQuery('/api/v1/market-editions', filters), '', signal), check);
    },
    async getEdition(input: string, localToken: string, signal: AbortSignal): Promise<EditionResult> {
      const editionId = input.trim().toLowerCase();
      if (!editionIdPattern.test(editionId)) return { kind: 'invalid-id' };

      try {
        const response = await get(`/api/v1/market-editions/${editionId}`, localToken, signal);
        if (!response.ok) {
          // The API's internal error details and bodies never enter screen state.
          void response.body?.cancel().catch(() => {});
          switch (response.status) {
            case 401: return { kind: 'login-required' };
            case 403: return { kind: 'forbidden' };
            case 404: return { kind: 'unavailable-edition' };
            default: return { kind: 'api-error', status: response.status };
          }
        }

        const data: unknown = await response.json();
        return isMarketEdition(data, editionId) ? { kind: 'ready', edition: data } : { kind: 'api-error' };
      } catch {
        return { kind: 'api-error' };
      }
    },
  };
}
