// The landing page's list of tests/expectations.yaml entries. What it has to
// get right: which list an issue is in, that an open issue with passing tests
// is not presented as closeable, and that nothing in it is a link unless the
// generator said the repository is allowlisted.
import { describe, it, expect, vi } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import ExpectationsPanel from '../src/components/ExpectationsPanel.vue';
import Overview from '../src/components/Overview.vue';

const ISSUE_KEY = 'github_issues/test_github_issues.py::test_github_issue[NCATSTranslator/Babel#900]';

function entry(issue, expect, extra = {}) {
  return { issue, expect, reason: `reason for ${issue}`, checked_on: '2026jul22', issue_linked: true, ...extra };
}

function report(expectations) {
  return {
    generated_at: '2026-12-02T00:00:00+00:00',
    run: {},
    github_issues_ran: true,
    targets: {},
    results: {
      // The id's case differs from the entry's, as a node ID's may.
      [ISSUE_KEY]: { kind: 'issue', issue: 'ncatstranslator/babel#900', outcomes: { ci: { o: 'passed' } } },
    },
    ...(expectations ? { expectations } : {}),
  };
}

const EXPECTATIONS = {
  issues: [
    entry('NCATSTranslator/Babel#900', 'pass'),
    entry('NCATSTranslator/Babel#1125', 'pass'),
    entry('NCATSTranslator/Babel#1109', 'fail'),
  ],
  sheet_rows: [
    { service: 'nodenorm', row: 131, expect: 'fail', reason: 'r', checked_on: '2026jul22' },
    { service: 'nodenorm', row: 7, expect: 'pass', reason: 'r', checked_on: '2026jul22' },
    { service: 'nameres', row: 5, expect: 'fail', reason: 'r', checked_on: '2026jul22' },
  ],
};

function mountPanel(expectations = EXPECTATIONS) {
  return mount(ExpectationsPanel, {
    props: { report: report(expectations), resultsUrl: '/babel-validation/results/' },
  });
}

function issuesIn(wrapper, group) {
  return wrapper.findAll(`tr[data-expectation="${group}"]`).map((row) => row.find('td').text());
}

describe('ExpectationsPanel', () => {
  it('lists held-open issues apart from closed ones expected to fail', () => {
    const wrapper = mountPanel();
    expect(issuesIn(wrapper, 'held-open')).toEqual([
      'NCATSTranslator/Babel#900',
      'NCATSTranslator/Babel#1125',
    ]);
    expect(issuesIn(wrapper, 'closed-failing')).toEqual(['NCATSTranslator/Babel#1109']);
    expect(wrapper.text()).toContain('Open issues whose BabelTests pass (2)');
    expect(wrapper.text()).toContain('Closed issues whose BabelTests are expected to fail (1)');
  });

  it('says an open issue with passing tests is not to be closed for that alone', () => {
    const text = mountPanel().text();
    expect(text).toContain('waiting for someone to verify the whole issue');
    expect(text).toContain('Do not close one just because its tests pass.');
  });

  it('shows each reason and the release it was recorded against', () => {
    const row = mountPanel().find('tr[data-expectation="closed-failing"]');
    expect(row.text()).toContain('reason for NCATSTranslator/Babel#1109');
    expect(row.text()).toContain('checked on 2026jul22');
  });

  it('links an issue to GitHub and to its test, and says when it did not run', () => {
    const rows = mountPanel().findAll('tr[data-expectation="held-open"]');
    const links = rows[0].findAll('a').map((a) => a.attributes('href'));
    expect(links).toEqual([
      'https://github.com/NCATSTranslator/Babel/issues/900',
      `/babel-validation/results/?all=1&test=${encodeURIComponent(ISSUE_KEY).replace(/%20/g, '+')}`,
    ]);
    // No result for #1125 in this run: nothing to link to.
    expect(rows[1].findAll('a')).toHaveLength(1);
    expect(rows[1].text()).toContain('not run');
  });

  it('names an issue the generator did not allowlist without linking it', () => {
    const wrapper = mountPanel({
      issues: [
        entry('biothings/NodeNormalizationAPI#61', 'fail', { issue_linked: undefined }),
        // Flagged, but not shaped like an issue id: still no link.
        entry('evil/repo#1/../../x', 'fail'),
      ],
      sheet_rows: [],
    });
    expect(wrapper.text()).toContain('biothings/NodeNormalizationAPI#61');
    const github = wrapper.findAll('a').filter((a) => a.attributes('href').includes('github.com'));
    expect(github).toHaveLength(0);
  });

  it('renders a hostile reason as text', () => {
    const wrapper = mountPanel({
      issues: [entry('NCATSTranslator/Babel#900', 'pass', { reason: '<img src=x onerror=alert(1)>' })],
      sheet_rows: [],
    });
    expect(wrapper.find('img').exists()).toBe(false);
    expect(wrapper.text()).toContain('<img src=x onerror=alert(1)>');
  });

  it('counts the overridden sheet rows per service and links each to its tests', () => {
    const wrapper = mountPanel();
    const nodenorm = wrapper.find('a[data-expectation-rows="nodenorm"]');
    const nameres = wrapper.find('a[data-expectation-rows="nameres"]');
    expect(nodenorm.text()).toBe('2 for NodeNorm');
    expect(nameres.text()).toBe('1 for NameRes');
    const params = new URLSearchParams(nodenorm.attributes('href').split('?')[1]);
    expect(Object.fromEntries(params)).toEqual({ all: '1', exp: '1', kinds: 'gsheet', q: 'nodenorm/' });
    expect(new URLSearchParams(nameres.attributes('href').split('?')[1]).get('q')).toBe('nameres/');
  });

  it('never links or identifies the sheet itself', () => {
    const html = mountPanel().html();
    expect(html).toContain('Babel Validation Google Sheet');
    expect(html).not.toContain('docs.google.com');
  });

  it('renders nothing for a report made without the file, or with no entries', () => {
    expect(mountPanel(null).find('.card').exists()).toBe(false);
    expect(mountPanel({ issues: [], sheet_rows: [] }).find('.card').exists()).toBe(false);
  });

  it('leaves out an entry that is not shaped like one', () => {
    const wrapper = mountPanel({
      issues: [entry('NCATSTranslator/Babel#900', 'constructor'), null, 'text'],
      sheet_rows: [{ service: 'constructor', row: 1, expect: 'fail' }],
    });
    expect(wrapper.find('.card').exists()).toBe(false);
  });
});

describe('Overview', () => {
  it('shows the panel on the landing page', async () => {
    const data = {
      ...report(EXPECTATIONS),
      targets: {
        ci: {
          nodenorm_status: {},
          nameres_status: {},
          counts: { passed: 1, failed: 0, xfailed: 0, xpassed: 0, skipped: 0, error: 0 },
          unreachable: false,
        },
      },
    };
    global.fetch = vi.fn().mockResolvedValue({ ok: true, json: async () => data });
    const wrapper = mount(Overview, {
      props: { dataUrl: '/data/report.json', resultsUrl: '/babel-validation/results/' },
    });
    await flushPromises();
    expect(wrapper.text()).toContain('Overridden expectations');
    expect(wrapper.findAll('tr[data-expectation="held-open"]')).toHaveLength(2);
  });
});
