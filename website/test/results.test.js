// Regression tests for the results page's client-side logic. Everything in the
// first block was a real bug: shared links that lost their page, and a query
// parameter that reached Object.prototype.
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import Results from '../src/components/Results.vue';

const TARGETS = ['dev', 'prod'];

function target() {
  return {
    nodenorm_url: 'https://nodenorm.example/',
    nameres_url: 'https://nameres.example/',
    nodenorm_status: {},
    nameres_status: {},
    counts: { passed: 1, failed: 0, xfailed: 0, xpassed: 0, skipped: 0, error: 0 },
    unreachable: false,
  };
}

// Enough rows to paginate: the default page size is 25.
function report(rowCount = 60) {
  const results = {};
  for (let i = 0; i < rowCount; i++) {
    results[`nodenorm/test_nodenorm_from_gsheet.py::test_normalization[row=${i}]`] = {
      kind: 'gsheet',
      row: i,
      category: i % 2 ? 'Diseases' : 'Genes',
      source: i % 3 ? 'Reported in an issue' : 'TAQA',
      outcomes: { dev: { o: 'failed' }, prod: { o: 'passed' } },
    };
  }
  return {
    generated_at: '2026-08-27T00:00:00+00:00',
    run: {},
    repos_allowlist: [],
    github_issues_ran: true,
    targets: Object.fromEntries(TARGETS.map((t) => [t, target()])),
    results,
    unattributed_counts: {},
  };
}

async function mountAt(query, data = report()) {
  window.history.replaceState(null, '', query);
  global.fetch = vi.fn().mockResolvedValue({ ok: true, json: async () => data });
  const wrapper = mount(Results, { props: { dataUrl: '/data/report.json' } });
  await flushPromises();
  return wrapper;
}

describe('Results URL state', () => {
  beforeEach(() => {
    window.history.replaceState(null, '', '/');
  });

  it('keeps the page a shared link asks for', async () => {
    const wrapper = await mountAt('/?page=2&ps=25');
    expect(wrapper.vm.page).toBe(2);
    expect(window.location.search).toContain('page=2');
  });

  it('resets to page 1 once the reader changes a filter', async () => {
    const wrapper = await mountAt('/?page=2');
    wrapper.vm.filters.q = 'diseases';
    await flushPromises();
    expect(wrapper.vm.page).toBe(1);
    expect(window.location.search).toContain('q=diseases');
  });

  it('restores filters without writing them back as edits', async () => {
    const wrapper = await mountAt('/?all=1&kinds=gsheet&has=failed&page=2');
    expect(wrapper.vm.filters.interestingOnly).toBe(false);
    expect(wrapper.vm.filters.kinds).toEqual(['gsheet']);
    expect(wrapper.vm.filters.has).toEqual(['failed']);
    expect(wrapper.vm.page).toBe(2);
  });

  it('ignores a ?test= key that is only on Object.prototype', async () => {
    const wrapper = await mountAt('/?test=constructor');
    expect(wrapper.vm.rows.every((row) => row.key !== 'constructor')).toBe(true);
    expect(wrapper.text()).not.toContain('[native code]');
  });

  it('pins a real ?test= row the filters would otherwise hide', async () => {
    const key = 'nodenorm/test_nodenorm_from_gsheet.py::test_normalization[row=59]';
    // 30 rows sort ahead of it, so a 25-row page cannot show it.
    const wrapper = await mountAt(`/?ps=25&test=${encodeURIComponent(key)}`);
    expect(wrapper.vm.rows[0].key).toBe(key);
  });

  it('gives the pinned row its own heading instead of repeating its kind', async () => {
    // The pinned row sits outside the sorted grouping, so it must not be read
    // as the start of its kind's block: that printed the kind heading twice,
    // once above the pinned row and once where the block actually began.
    const key = 'nodenorm/test_nodenorm_from_gsheet.py::test_normalization[row=59]';
    const wrapper = await mountAt(`/?ps=25&test=${encodeURIComponent(key)}`);
    const headings = wrapper.vm.rows.map((_, i) => wrapper.vm.kindHeading(i)).filter(Boolean);
    expect(headings).toEqual(['Linked test', 'Babel Validation Google Sheet']);
  });
});

describe('Results filters', () => {
  it('round-trips the category, source and environment filters through the URL', async () => {
    const wrapper = await mountAt('/?cat=Diseases&src=TAQA&env=dev&has=failed');
    expect(wrapper.vm.filters.cat).toBe('Diseases');
    expect(wrapper.vm.filters.src).toBe('TAQA');
    expect(wrapper.vm.filters.env).toBe('dev');
    wrapper.vm.filters.q = 'row';
    await flushPromises();
    const params = new URLSearchParams(window.location.search);
    expect([params.get('cat'), params.get('src'), params.get('env')]).toEqual([
      'Diseases',
      'TAQA',
      'dev',
    ]);
  });

  it('applies the outcome filter to the chosen environment only', async () => {
    const wrapper = await mountAt('/?env=prod&has=failed');
    // Every row passes in prod and fails in dev, so nothing matches.
    expect(wrapper.vm.filteredRows).toHaveLength(0);
    wrapper.vm.filters.env = 'dev';
    await flushPromises();
    expect(wrapper.vm.filteredRows.length).toBeGreaterThan(0);
  });

  it('matches nothing when ?env= names only an Object.prototype key', async () => {
    // outcomes is a plain object parsed from JSON, so `outcomes.constructor` is
    // truthy with an undefined .o. Indexed rather than checked, the environment
    // filter then matched every row instead of none.
    const wrapper = await mountAt('/?env=constructor');
    expect(wrapper.vm.filteredRows).toHaveLength(0);
    wrapper.vm.filters.env = 'toString';
    await flushPromises();
    expect(wrapper.vm.filteredRows).toHaveLength(0);
  });

  it('withholds every detail of a blocklist row, whatever the report carries', async () => {
    const key = 'nameres/test_blocklist.py::test_check_blocklist_entry[blocklist_entry47]';
    const data = report(2);
    // A generator regression that started emitting these must not leak them here.
    data.results[key] = {
      kind: 'blocklist',
      query_id: 'SECRET:12345',
      query_label: 'a blocked term',
      issue: 'NCATSTranslator/Babel#71',
      source: 'the blocklist sheet',
      outcomes: { dev: { o: 'failed', msg: 'blocked term SECRET:12345 was returned' } },
    };
    const wrapper = await mountAt(`/?all=1&test=${encodeURIComponent(key)}`, data);
    const text = wrapper.text();
    expect(text).toContain('blocklist entry (details withheld)');
    for (const secret of ['SECRET:12345', 'a blocked term', 'Babel#71', 'the blocklist sheet']) {
      expect(text).not.toContain(secret);
    }
  });
});

describe('Results expectations', () => {
  const OVERRIDDEN = 'nodenorm/test_nodenorm_from_gsheet.py::test_normalization[row=1]';
  const BLOCKLIST = 'nameres/test_blocklist.py::test_check_blocklist_entry[blocklist_entry47]';

  // Row 1 has an entry; so, wrongly, does a blocklist row.
  function overridden(expectation = {}) {
    const data = report(4);
    data.results[OVERRIDDEN].expectation = {
      expect: 'fail',
      reason: 'NodeNorm ES returns null for this CURIE',
      checked_on: '2026jul22',
      issue: 'NCATSTranslator/Babel#12',
      issue_linked: true,
      ...expectation,
    };
    data.results[BLOCKLIST] = {
      kind: 'blocklist',
      expectation: { expect: 'fail', reason: 'a blocked term', checked_on: '2026jul22' },
      outcomes: { dev: { o: 'failed' } },
    };
    return data;
  }

  it('marks an overridden test, and only that one', async () => {
    const wrapper = await mountAt('/?all=1', overridden());
    const marked = wrapper
      .findAll('tbody tr[role="button"]')
      .filter((row) => row.text().includes('expectations.yaml overrides'));
    expect(marked).toHaveLength(1);
    expect(marked[0].text()).toContain('row 1');
    expect(marked[0].text()).toContain('expected to fail: expectations.yaml overrides the sheet');
    expect(marked[0].find('.badge[title]').attributes('title')).toBe(
      'NodeNorm ES returns null for this CURIE'
    );
  });

  it('shows the reason and the tracked issue in the expanded row', async () => {
    const wrapper = await mountAt(`/?all=1&test=${encodeURIComponent(OVERRIDDEN)}`, overridden());
    const note = wrapper.find('[data-expectation-note]');
    expect(note.text()).toContain('expected to fail');
    expect(note.text()).toContain('last checked against Babel 2026jul22');
    // The reason is quoted, set apart from the page's own sentence about the entry.
    expect(note.find('blockquote').text()).toBe('NodeNorm ES returns null for this CURIE');
    expect(note.find('a').attributes('href')).toBe('https://github.com/NCATSTranslator/Babel/issues/12');
  });

  it('names an issue outside the allowlist without linking it', async () => {
    const data = overridden({ issue: 'biothings/NodeNormalizationAPI#61', issue_linked: undefined });
    const wrapper = await mountAt(`/?all=1&test=${encodeURIComponent(OVERRIDDEN)}`, data);
    const note = wrapper.find('[data-expectation-note]');
    expect(note.text()).toContain('biothings/NodeNormalizationAPI#61');
    expect(note.find('a').exists()).toBe(false);
  });

  it('renders a hostile reason as text, in the row and in its tooltip', async () => {
    const data = overridden({ reason: '<img src=x onerror=alert(1)>' });
    const wrapper = await mountAt(`/?all=1&test=${encodeURIComponent(OVERRIDDEN)}`, data);
    expect(wrapper.find('img').exists()).toBe(false);
    expect(wrapper.find('[data-expectation-note]').text()).toContain('<img src=x onerror=alert(1)>');
  });

  it('filters to the overridden tests with ?exp=1, and keeps it in the URL', async () => {
    const wrapper = await mountAt('/?all=1&exp=1', overridden());
    expect(wrapper.vm.filters.exp).toBe(true);
    // Not the blocklist row, whatever the report says about it.
    expect(wrapper.vm.filteredRows.map((row) => row.key)).toEqual([OVERRIDDEN]);
    wrapper.vm.filters.q = 'row';
    await flushPromises();
    expect(new URLSearchParams(window.location.search).get('exp')).toBe('1');
  });

  it('switches the filter on from the filter bar', async () => {
    const wrapper = await mountAt('/?all=1', overridden());
    await wrapper.find('#overridden-only').setValue(true);
    await flushPromises();
    expect(wrapper.vm.filteredRows.map((row) => row.key)).toEqual([OVERRIDDEN]);
    expect(window.location.search).toContain('exp=1');
  });

  it('narrows to one service by the directory in the key, as the landing page links', async () => {
    const data = overridden();
    data.results['nameres/test_nameres_from_gsheet.py::test_label[row=5]'] = {
      kind: 'gsheet',
      row: 5,
      expectation: { expect: 'pass', reason: 'now the top hit', checked_on: '2026jul22' },
      outcomes: { dev: { o: 'passed' } },
    };
    const wrapper = await mountAt('/?all=1&exp=1&kinds=gsheet&q=nameres%2F', data);
    expect(wrapper.vm.filteredRows.map((row) => row.result.row)).toEqual([5]);
  });

  it('says nothing about a blocklist row that carries an entry', async () => {
    const wrapper = await mountAt(`/?all=1&test=${encodeURIComponent(BLOCKLIST)}`, overridden());
    const row = wrapper
      .findAll('tbody tr[role="button"]')
      .find((tr) => tr.text().includes('blocklist entry (details withheld)'));
    expect(row.text()).not.toContain('expectations.yaml');
    expect(wrapper.html()).not.toContain('a blocked term');
  });
});

describe('Results pagination', () => {
  it('really disables the arrow at each end, and never renders page 0', async () => {
    // Bootstrap's .disabled class only styles the <li>: the button underneath
    // stayed focusable, and activating Previous on page 1 set page to 0, which
    // slices a negative window and blanks the table.
    const wrapper = await mountAt('/?ps=25');
    const [previous, next] = wrapper.findAll('.pagination button');
    expect(previous.attributes('disabled')).toBeDefined();
    expect(next.attributes('disabled')).toBeUndefined();

    await previous.trigger('click');
    expect(wrapper.vm.currentPage).toBe(1);
    expect(wrapper.vm.rows.length).toBeGreaterThan(0);

    wrapper.vm.page = wrapper.vm.pageCount;
    await flushPromises();
    const [, last] = wrapper.findAll('.pagination button');
    expect(last.attributes('disabled')).toBeDefined();
  });
});

describe('Results pattern filter', () => {
  it('shows only the rows matching a ?sig= pattern, and rejects a malformed one', async () => {
    const data = report(4);
    data.results['nodenorm/x.py::t[odd]'] = {
      kind: 'gsheet',
      row: 999,
      category: 'Genes',
      outcomes: { dev: { o: 'failed' }, prod: { o: 'failed' } },
    };
    let wrapper = await mountAt('/?sig=FF', data);
    expect(wrapper.vm.filteredRows.map((r) => r.key)).toEqual(['nodenorm/x.py::t[odd]']);

    wrapper = await mountAt('/?sig=<script>', data);
    expect(wrapper.vm.filters.sig).toBe('');
    expect(wrapper.vm.filteredRows.length).toBeGreaterThan(1);
  });
});

describe('FilterBar', () => {
  it('toggles an outcome chip on and off, and shows it in the URL', async () => {
    const wrapper = await mountAt('/');
    const chip = wrapper
      .findAll('button')
      .find((button) => button.text() === 'failed');
    await chip.trigger('click');
    await flushPromises();
    expect(wrapper.vm.filters.has).toEqual(['failed']);
    expect(chip.classes()).toContain('btn-secondary');
    expect(chip.attributes('aria-pressed')).toBe('true');
    expect(window.location.search).toContain('has=failed');

    await chip.trigger('click');
    await flushPromises();
    expect(wrapper.vm.filters.has).toEqual([]);
    expect(window.location.search).not.toContain('has=');
  });

  it('clears every filter at once, and empties the query string with them', async () => {
    const wrapper = await mountAt('/?all=1&q=row&kinds=gsheet&cat=Genes&env=dev&page=2');
    const reset = wrapper.findAll('button').find((button) => button.text() === 'Reset');
    await reset.trigger('click');
    await flushPromises();
    expect(wrapper.vm.filters).toEqual({
      interestingOnly: true,
      q: '',
      kinds: [],
      has: [],
      cat: '',
      src: '',
      env: '',
      sig: '',
      exp: false,
    });
    expect(window.location.search).toBe('');
  });
});

// Layout.astro emits <base href="/babel-validation/">, and history.replaceState
// resolves a *relative* URL against the document base rather than the current
// path — so `?q=...` silently moved the address bar from /results/ to the
// Dashboard, which ignores every one of these parameters. jsdom has no <base>,
// so the only thing that catches a regression is the shape of the URL we pass.
describe('the URL written back to the address bar', () => {
  it('is absolute, so it cannot be re-based onto another page', async () => {
    const wrapper = await mountAt('/results/');
    const replaceState = vi.spyOn(window.history, 'replaceState');

    await wrapper.find('input[type="search"]').setValue('row=3');
    await flushPromises();

    expect(replaceState).toHaveBeenCalled();
    for (const [, , url] of replaceState.mock.calls) {
      expect(url.startsWith('/results/')).toBe(true);
    }
    replaceState.mockRestore();
  });

  it('never shares a page number the results do not have', async () => {
    const wrapper = await mountAt('/results/?all=1&page=9999');
    expect(wrapper.vm.page).toBe(9999);
    expect(wrapper.vm.pageCount).toBeLessThan(9999);

    // Expanding a row rewrites the URL without touching the page — unlike a
    // filter edit, which resets it to 1 and would hide the bug being tested.
    await wrapper.findAll('tbody tr[role="button"]')[0].trigger('click');
    await flushPromises();

    expect(window.location.search).toContain('test=');
    expect(window.location.search).not.toContain('page=9999');
    expect(wrapper.vm.page).toBe(wrapper.vm.pageCount);
  });
});

