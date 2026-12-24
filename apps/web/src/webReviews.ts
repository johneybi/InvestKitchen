import type { ApiClient } from '../../../packages/investkitchen-client/apiClient';
import { isObject } from '../../../packages/investkitchen-client/researchThesis';

const reviewId = /^[A-Za-z0-9_-]{43}$/;
const hash = /^[a-f0-9]{64}$/;
let recoveryOwner = '';

export function setReviewOwner(subject = '') {
  recoveryOwner = subject;
}

function recoveryKey(domain: string) {
  return `ik-review:${encodeURIComponent(recoveryOwner)}:${domain}`;
}
export type Review = {
  request_id: string;
  content_hash: string;
  domain: string;
  target: string;
  expires_at: number;
  review: Record<string, unknown>;
};
export type ReviewResult = {
  request_id: string;
  domain: string;
  target: string;
  status: 'pending' | 'cancelled' | 'expired' | 'applied';
  result: Record<string, unknown> | null;
};

export function reviewError(kind: string) {
  switch (kind) {
    case 'login-required': return '다시 로그인한 후 확인하세요.';
    case 'forbidden': return '권한 또는 자료 범위를 확인하세요.';
    case 'conflict': return '기준 자료가 변경됐습니다. 다시 조회하고 검토하세요.';
    case 'review-expired': return '검토가 만료됐습니다. 새 검토를 시작하세요.';
    case 'invalid-request': return '입력한 자료 형식이나 크기를 확인하세요.';
    default: return '로컬 서비스의 결과를 확인할 수 없습니다.';
  }
}

export function createWebReviews(api: ApiClient, domain: string) {
  const matches = (value: unknown, target?: string): value is Record<string, unknown> =>
    isObject(value) && typeof value.request_id === 'string' && reviewId.test(value.request_id) &&
    value.domain === domain && typeof value.target === 'string' && (target === undefined || value.target === target);
  const validResult = (value: unknown, id: string, target?: string): value is ReviewResult =>
    matches(value, target) && value.request_id === id && (value.status === 'applied'
      ? isObject(value.result) : ['pending', 'cancelled', 'expired'].includes(String(value.status)) && value.result === null);
  return {
    preview(target: string, values: unknown, signal: AbortSignal) {
      return api.localWrite(`/api/v1/${domain}/previews`, { target, values }, (value): value is Review =>
        matches(value, target) && typeof value.content_hash === 'string' && hash.test(value.content_hash) &&
        typeof value.expires_at === 'number' && Number.isSafeInteger(value.expires_at) && isObject(value.review), signal);
    },
    decide(review: Review, action: 'approve' | 'cancel', signal: AbortSignal) {
      const { request_id, content_hash, target } = review;
      return api.localWrite(`/api/v1/reviews/${request_id}/decisions`, { request_id, content_hash, action },
        (value): value is ReviewResult => validResult(value, request_id, target), signal);
    },
    result(id: string, signal: AbortSignal) {
      return api.localRead(`/api/v1/review-results/${id}`,
        (value): value is ReviewResult => validResult(value, id), signal);
    },
  };
}

export function readRecovery(domain: string) {
  if (!recoveryOwner) return '';
  try {
    const id = sessionStorage.getItem(recoveryKey(domain));
    return id && reviewId.test(id) ? id : '';
  } catch {
    return '';
  }
}

export function saveRecovery(domain: string, id: string) {
  if (!recoveryOwner) return;
  try {
    if (id) sessionStorage.setItem(recoveryKey(domain), id);
    else sessionStorage.removeItem(recoveryKey(domain));
  } catch {
    // The current card can still query its request within this tab.
  }
}
