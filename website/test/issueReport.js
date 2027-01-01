// A small report with three GitHub issue tests and a sheet row, and the results
// page mounted on it, for the tests of issue rows and of ?issue= links.
import { vi } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import Results from '../src/components/Results.vue';

export const TARGETS = ['dev', 'prod'];
export const keyOf = (issue) => `github_issues/test_github_issues.py::test_github_issue[${issue}]`;
export const OPEN = 'NCATSTranslator/Babel#86';
export const FIXED = 'NCATSTranslator/Babel#101';
export const PENDING = 'NCATSTranslator/Babel#1109';

export function issue(id, state, outcomes, extra = {}) {
  return {
    kind: 'issue',
    issue: id,
    state,
    title: `Title of ${id}`,
    asserts: {
      total: 1,
      statements: [{ text: 'A:1 resolves with B:2', curies: ['A:1', 'B:2'] }],
    },
    outcomes: Object.fromEntries(TARGETS.map((t, i) => [t, { o: outcomes[i] ?? outcomes[0] }])),
    ...extra,
  };
}

export function report(overrides = {}) {
  const target = {
    nodenorm_url: 'https://nodenorm.example/',
    nameres_url: 'https://nameres.example/',
    nodenorm_status: {},
    nameres_status: {},
  };
  return {
    targets: Object.fromEntries(TARGETS.map((t) => [t, target])),
    results: {
      [keyOf(FIXED)]: issue(FIXED, 'closed', ['passed']),
      [keyOf(OPEN)]: issue(OPEN, 'open', ['xfailed', 'xpassed']),
      [keyOf(PENDING)]: issue(PENDING, 'closed', ['xfailed'], {
        expectation: { expect: 'fail', reason: 'Not released yet', checked_on: '2026jul22' },
      }),
      'nodenorm/test_nodenorm_from_gsheet.py::test_normalization[row=1]': {
        kind: 'gsheet',
        row: 1,
        query_id: 'A:1',
        outcomes: { dev: { o: 'xfailed' }, prod: { o: 'xfailed' } },
      },
      ...overrides,
    },
  };
}

export async function mountAt(query, data = report()) {
  window.history.replaceState(null, '', query);
  global.fetch = vi.fn().mockResolvedValue({ ok: true, json: async () => data });
  const wrapper = mount(Results, { props: { dataUrl: '/data/report.json' } });
  await flushPromises();
  return wrapper;
}
