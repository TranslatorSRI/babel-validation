// Which Babel release Translator's knowledge graphs are on: the summary in the
// Environments table and on the cards, and the list of graphs behind it.
import { describe, it, expect, vi } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import GraphReleases from '../src/components/GraphReleases.vue';
import Overview from '../src/components/Overview.vue';
import StatusMatrix from '../src/components/StatusMatrix.vue';
import { graphTierSummary, graphTierTitle } from '../src/reportData.js';

const graph = (name, babel_version) => ({
  name,
  babel_version,
  version: '1.0.2',
  build_date: '2026-10-04T02:03:17Z',
  biolink_version: '4.4.4',
});

const ONE = { url: 'https://r.example/metadata/tier_0', releases: { '2026jul22': 1 }, unreadable: 0, graphs: [graph('translator_kg', '2026jul22')] };
const MIXED = {
  url: 'https://r.example/metadata/tier_1',
  releases: { '2026jul22': 1, '2025sep1': 2 },
  unreadable: 0,
  graphs: [graph('goa', '2025sep1'), graph('ctd', '2025sep1'), graph('ctkp', '2026jul22')],
};
const UNIFORM = { ...MIXED, releases: { '2025sep1': 2 }, graphs: MIXED.graphs.slice(0, 2) };

function target(graph_tiers) {
  return {
    nodenorm_status: { status: 'running', babel_version: '2026jul22', databases: {} },
    nameres_status: { status: 'ok', babel_version: '2026jul22' },
    counts: { passed: 1, failed: 0, xfailed: 0, xpassed: 0, skipped: 0, error: 0 },
    unreachable: false,
    graph_tiers,
  };
}

const TARGETS = {
  exp: target(null),
  dev: target({ tier_0: ONE, tier_1: UNIFORM }),
  ci: target({ tier_0: ONE, tier_1: MIXED }),
};

describe('graphTierSummary', () => {
  it('names the release, or how many graphs are on the newest', () => {
    expect(graphTierSummary(ONE)).toBe('2026jul22');
    expect(graphTierSummary(UNIFORM)).toBe('2025sep1 (all 2)');
    expect(graphTierSummary(UNIFORM, true)).toBe('2025sep1');
    expect(graphTierSummary(MIXED)).toBe('1 of 3 on 2026jul22');
    expect(graphTierSummary(MIXED, true)).toBe('1/3 on 2026jul22');
    expect(graphTierTitle(MIXED)).toBe('2026jul22: 1 graph, 2025sep1: 2 graphs');
  });

  it('counts a graph with no readable release against the tier', () => {
    const tier = { ...UNIFORM, unreadable: 1 };
    expect(graphTierSummary(tier)).toBe('2 of 3 on 2025sep1');
    expect(graphTierTitle(tier)).toBe('2025sep1: 2 graphs, unreadable: 1 graph');
    expect(graphTierSummary({ ...UNIFORM, releases: {}, unreadable: 1 })).toBe('unreadable');
  });

  it('shows an error, and nothing where there is no Retriever', () => {
    expect(graphTierSummary({ url: 'u', error: 'Timeout' })).toBe('Timeout');
    expect(graphTierSummary(null)).toBe(null);
  });
});

describe('the Environments table', () => {
  function cells(targets, label) {
    const wrapper = mount(StatusMatrix, {
      props: { report: { targets }, targetNames: Object.keys(targets) },
    });
    return wrapper
      .findAll('tbody tr[data-section="graphs"]')
      .find((tr) => tr.find('th').text() === label)
      ?.findAll('td');
  }

  it('shades a mix, and only a mix', () => {
    const [exp, dev, ci] = cells(TARGETS, 'Tier 1');
    expect(exp.text()).toBe('—');
    expect(dev.classes()).not.toContain('cell-differs');
    expect(ci.classes()).toContain('cell-differs');
    expect(ci.find('a').attributes('href')).toBe('https://r.example/metadata/tier_1');
    expect(ci.attributes('title')).toBe('2026jul22: 1 graph, 2025sep1: 2 graphs');
  });

  it('marks an error and an unreadable release as broken', () => {
    const targets = {
      dev: target({ tier_0: ONE, tier_1: { url: 'u', error: 'Timeout' } }),
      ci: target({ tier_0: ONE, tier_1: { ...MIXED, unreadable: 1 } }),
    };
    for (const cell of cells(targets, 'Tier 1')) expect(cell.classes()).toContain('cell-broken');
  });

  it('leaves the section out of a report from before graphs were recorded', () => {
    const old = target(undefined);
    expect(cells({ dev: old }, 'Tier 0')).toBeUndefined();
    const wrapper = mount(StatusMatrix, { props: { report: { targets: { dev: old } }, targetNames: ['dev'] } });
    expect(wrapper.text()).not.toContain('Knowledge graphs');
  });
});

describe('GraphReleases', () => {
  const mountWith = (targets) =>
    mount(GraphReleases, { props: { targets, targetNames: Object.keys(targets) } });

  it('lists every graph, with a column per environment that has a Retriever', () => {
    const wrapper = mountWith(TARGETS);
    expect(wrapper.findAll('thead th').map((th) => th.text())).toEqual(['Tier', 'Graph', 'dev', 'ci']);
    const rows = wrapper.findAll('tbody tr').map((tr) => tr.findAll('th, td').map((c) => c.text()));
    expect(rows).toEqual([
      ['Tier 0', 'translator_kg', '2026jul22', '2026jul22'],
      ['Tier 1', 'ctd', '2025sep1', '2025sep1'],
      ['Tier 1', 'ctkp', '—', '2026jul22'],
      ['Tier 1', 'goa', '2025sep1', '2025sep1'],
    ]);
    expect(wrapper.find('tbody td div').attributes('title')).toBe(
      'version 1.0.2, built 2026-10-04, Biolink model 4.4.4'
    );
  });

  it('shows an unreadable release, a repeated name and a hostile name as they are', () => {
    const graphs = [graph('constructor', null), graph('a', '2025sep1'), graph('a', '2026jul22'), graph('<b>x</b>', '2025sep1')];
    const wrapper = mountWith({ ci: target({ tier_0: { error: 'Timeout' }, tier_1: { ...MIXED, graphs } }) });
    const text = wrapper.text();
    expect(text).toContain('constructor');
    expect(text).toContain('unreadable');
    expect(text).toContain('<b>x</b>');
    const repeated = wrapper.findAll('tbody tr').find((tr) => tr.find('th').text() === 'a');
    expect(repeated.findAll('td div').map((d) => d.text())).toEqual(['2025sep1', '2026jul22']);
  });

  it('renders nothing when no environment has a Retriever', () => {
    expect(mountWith({ exp: target(null), dev: target(undefined) }).find('details').exists()).toBe(false);
  });
});

describe('the environment cards', () => {
  it('say what the graphs are on, where there is a Retriever', async () => {
    const report = { generated_at: 'now', run: {}, github_issues_ran: true, targets: TARGETS, results: {} };
    global.fetch = vi.fn().mockResolvedValue({ ok: true, json: async () => report });
    const wrapper = mount(Overview, { props: { dataUrl: '/d', resultsUrl: '/r/' } });
    await flushPromises();
    const lines = wrapper.findAll('[data-graphs]').map((el) => el.findAll('div').map((d) => d.text()));
    expect(lines).toEqual([
      ['T0 2026jul22', 'T1 2025sep1'],
      ['T0 2026jul22', 'T1 1/3 on 2026jul22'],
    ]);
  });
});
