// What the results page says about a GitHub issue test: the issue's title and
// state, the badges in words, and what is tested. Titles and assertions are
// written by whoever filed the issue, so several of these feed the page text
// that must stay text.
import { describe, it, expect, beforeEach } from 'vitest';
import {
  curiesExplorerLink,
  issueAssertions,
  issueOutcomeMeaning,
  issueState,
  outcomeLabel,
  searchText,
} from '../src/reportData.js';
import { FIXED, OPEN, PENDING, TARGETS, issue, keyOf, mountAt, report } from './issueReport.js';

const query = () => new URLSearchParams(window.location.search);
const labels = (wrapper) => wrapper.vm.rows.map((row) => row.label);

describe('the words for an issue test', () => {
  const entry = (expect) => ({ expectation: { expect, reason: 'r', checked_on: '2026jul22' } });
  const open = issue(OPEN, 'open', ['xfailed']);
  const closed = issue(FIXED, 'closed', ['passed']);

  it('puts an expected failure and an unexpected pass in words', () => {
    expect(outcomeLabel(open, 'xfailed')).toBe('known bug');
    expect(outcomeLabel(open, 'xpassed')).toBe('now passes');
    expect(outcomeLabel({ ...closed, ...entry('fail') }, 'xfailed')).toBe('fix pending');
    expect(outcomeLabel({ ...closed, ...entry('fail') }, 'xpassed')).toBe('now passes');
  });

  it('keeps the other badges, and every badge of another kind of test', () => {
    for (const result of [open, closed]) {
      expect(outcomeLabel(result, 'passed')).toBe('pass');
      expect(outcomeLabel(result, 'failed')).toBe('FAIL');
      expect(outcomeLabel(result, 'error')).toBe('ERR');
    }
    expect(outcomeLabel({ kind: 'gsheet', state: 'open' }, 'xfailed')).toBe('xfail');
    expect(outcomeLabel({ kind: 'gsheet' }, 'xpassed')).toBe('XPASS');
  });

  it('does not guess about an issue whose state was not recorded', () => {
    for (const state of [undefined, 'constructor', 7]) {
      const result = issue(OPEN, state, ['xfailed']);
      expect(issueState(result)).toBeNull();
      expect(outcomeLabel(result, 'xfailed')).toBe('xfail');
      expect(issueOutcomeMeaning(result, 'xfailed')).toBeNull();
    }
  });

  it('explains each outcome by what was expected of the issue', () => {
    expect(issueOutcomeMeaning(open, 'xfailed')).toContain('as expected');
    expect(issueOutcomeMeaning(open, 'xpassed')).toContain('check before closing');
    expect(issueOutcomeMeaning(open, 'failed')).toContain('outage');
    expect(issueOutcomeMeaning(closed, 'passed')).toContain('closed and every test passes');
    expect(issueOutcomeMeaning(closed, 'failed')).toContain('the problem may be back');
    // Held open although its tests pass: a pass needs explaining and a failure is news.
    expect(issueOutcomeMeaning({ ...open, ...entry('pass') }, 'passed')).toContain('still open');
    expect(issueOutcomeMeaning({ ...open, ...entry('pass') }, 'failed')).toContain(
      'expected to pass'
    );
    expect(issueOutcomeMeaning({ ...closed, ...entry('fail') }, 'xfailed')).toContain(
      'closed but at least one of its tests still fails'
    );
  });
});

describe('what an issue asserts', () => {
  it('is null for anything that is not a list of statements', () => {
    for (const asserts of [undefined, null, 'x', {}, { statements: 'x' }, { statements: [null, {}] }]) {
      expect(issueAssertions({ kind: 'issue', asserts })).toBeNull();
    }
    expect(issueAssertions({ ...issue(OPEN, 'open', ['passed']), kind: 'blocklist' })).toBeNull();
  });

  it('encodes its CURIEs into the Explorer link, and links nothing without any', () => {
    const result = { outcomes: { dev: {} } };
    expect(curiesExplorerLink(['A:1&x=#y'], result, TARGETS)).toBe(
      'https://translatorsri.github.io/babel-explorer/nodenorm/?curie=A%3A1%26x%3D%23y&target=dev'
    );
    expect(curiesExplorerLink([], result, TARGETS)).toBeNull();
  });

  it('can be searched, for an issue only', () => {
    const result = issue(OPEN, 'open', ['xfailed']);
    expect(searchText('k', result)).toContain('b:2');
    expect(searchText('k', result)).toContain('title of');
    expect(searchText('k', { ...result, kind: 'blocklist' })).not.toContain('b:2');
  });
});

describe('issue rows', () => {
  beforeEach(() => window.history.replaceState(null, '', '/'));

  it('show the title, the state and the badge in words, in order of number', async () => {
    const wrapper = await mountAt('/?all=1&kinds=issue');
    expect(labels(wrapper)).toEqual([OPEN, FIXED, PENDING]);
    const row = wrapper.find('tr[role="button"]');
    expect(row.find('[data-issue-title]').text()).toBe(`Title of ${OPEN}`);
    expect(row.find('[data-issue-state]').text()).toBe('open');
    expect(row.findAll('.outcome').map((b) => b.text())).toEqual(['known bug', 'now passes']);
  });

  it('say what each outcome means, once for the environments that share it', async () => {
    const wrapper = await mountAt(`/?issue=${encodeURIComponent(OPEN)}`);
    const lines = wrapper.findAll('[data-issue-outcomes] li').map((li) => li.text());
    expect(lines).toHaveLength(2);
    expect(lines[0]).toMatch(/^known bug\s+on dev:/);
    const all = await mountAt(`/?issue=${encodeURIComponent(FIXED)}`);
    expect(all.find('[data-issue-outcomes]').text()).toContain('on every environment');
  });

  it('render a hostile title and assertion as text', async () => {
    const hostile = '<img src=x onerror=alert(1)>';
    const data = report({
      [keyOf(OPEN)]: issue(OPEN, 'open', ['xfailed'], {
        title: hostile,
        asserts: { total: 1, statements: [{ text: hostile, curies: [] }] },
      }),
    });
    const wrapper = await mountAt(`/?issue=${encodeURIComponent(OPEN)}`, data);
    expect(wrapper.find('img').exists()).toBe(false);
    expect(wrapper.find('[data-issue-title]').text()).toBe(hostile);
    expect(wrapper.find('[data-issue-assertions]').text()).toContain(hostile);
  });

  it('list the first assertions, then all of them, and say when the report has fewer', async () => {
    const statements = Array.from({ length: 30 }, (_, i) => ({ text: `A:${i} resolves`, curies: [] }));
    const data = report({
      [keyOf(OPEN)]: issue(OPEN, 'open', ['xfailed'], { asserts: { total: 400, statements } }),
    });
    const wrapper = await mountAt(`/?issue=${encodeURIComponent(OPEN)}`, data);
    const list = () => wrapper.find('[data-issue-assertions]');
    expect(list().findAll('li')).toHaveLength(20);
    expect(list().text()).toContain('400 checks');
    await list().find('button').trigger('click');
    expect(list().findAll('li')).toHaveLength(30);
    expect(list().text()).toContain('The issue has the rest');
  });

  it('are found by a CURIE their assertions name', async () => {
    const data = report({
      [keyOf(OPEN)]: issue(OPEN, 'open', ['xfailed'], {
        asserts: { total: 1, statements: [{ text: 'X:9 resolves', curies: ['X:9'] }] },
      }),
    });
    const wrapper = await mountAt('/?all=1&q=x%3A9', data);
    expect(labels(wrapper)).toEqual([OPEN]);
  });

  it('work for a report made before titles and assertions were published', async () => {
    const { kind, issue: id, outcomes } = issue(OPEN, 'open', ['xfailed']);
    const wrapper = await mountAt(
      `/?issue=${encodeURIComponent(OPEN)}`,
      report({ [keyOf(OPEN)]: { kind, issue: id, outcomes } })
    );
    expect(wrapper.find('tr[role="button"] .outcome').text()).toBe('xfail');
    expect(wrapper.find('[data-issue-assertions]').exists()).toBe(false);
  });
});

describe('the note under the filters', () => {
  it('counts the chosen kind, and its button shows the rest', async () => {
    const wrapper = await mountAt('/?kinds=issue');
    expect(labels(wrapper)).toEqual([OPEN]);
    expect(wrapper.text()).toContain('1 of 3');
    const button = wrapper.findAll('button').find((b) => b.text() === 'Show all 3 GitHub issue tests');
    await button.trigger('click');
    expect(labels(wrapper)).toEqual([OPEN, FIXED, PENDING]);
    expect(query().get('all')).toBe('1');
  });

  it('counts every test when no kind or several are chosen', async () => {
    expect((await mountAt('/')).text()).toContain('Show all 4 tests');
    expect((await mountAt('/?kinds=issue,gsheet')).text()).toContain('Show all 4 tests');
  });
});
