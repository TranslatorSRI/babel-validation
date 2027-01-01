// The odd-one-out shading is the whole point of showing environments side by
// side, and it had no test before the redesign split it into its own component.
import { describe, it, expect } from 'vitest';
import { mount } from '@vue/test-utils';
import StatusMatrix from '../src/components/StatusMatrix.vue';

const TARGETS = ['exp', 'dev', 'prod'];

function target(babel, extra = {}) {
  return {
    nodenorm_status: { status: 'running', babel_version: babel, databases: {}, ...extra.nodenorm },
    nameres_status: { status: 'running', ...extra.nameres },
    counts: { passed: 1, failed: 0, xfailed: 0, xpassed: 0, skipped: 0, error: 0 },
    unreachable: false,
  };
}

function mountWith(targets) {
  return mount(StatusMatrix, {
    props: { report: { targets }, targetNames: Object.keys(targets) },
  });
}

function row(wrapper, section, label) {
  return wrapper
    .findAll(`tbody tr[data-section="${section}"]`)
    .find((tr) => tr.find('th').text() === label);
}

function babelRow(wrapper, section = 'nodenorm') {
  return row(wrapper, section, 'Babel version')
    .findAll('td')
    .map((td) => td.classes().join(' '));
}

describe('StatusMatrix', () => {
  it('shades only the environment that disagrees', () => {
    const wrapper = mountWith({
      exp: target('2025oct1'),
      dev: target('2025sep1'),
      prod: target('2025sep1'),
    });
    const [exp, dev, prod] = babelRow(wrapper);
    expect(exp).toContain('cell-differs');
    expect(dev).not.toContain('cell-differs');
    expect(prod).not.toContain('cell-differs');
  });

  it('shades nothing when every environment agrees', () => {
    const wrapper = mountWith(Object.fromEntries(TARGETS.map((t) => [t, target('2025sep1')])));
    expect(babelRow(wrapper).join(' ')).not.toContain('cell-differs');
  });

  it('marks a status error as danger, not as a minority value', () => {
    const wrapper = mountWith({
      exp: target('2025sep1'),
      dev: target('2025sep1'),
      prod: target('2025sep1', { nodenorm: { error: 'ConnectionError', status: undefined } }),
    });
    expect(row(wrapper, 'nodenorm', 'Status').findAll('td')[2].classes()).toContain(
      'cell-broken'
    );
  });

  it('gives NodeNorm and NameRes a Babel version each, shaded independently', () => {
    // On test, NodeNorm was on 2025sep1 while NameRes had moved to 2026jul22:
    // a single Babel row, read from NodeNorm, hid that entirely.
    const wrapper = mountWith({
      exp: target('2026jul22', { nameres: { babel_version: '2026jul22' } }),
      dev: target('2026jul22', { nameres: { babel_version: '2026jul22' } }),
      prod: target('2025sep1', { nameres: { babel_version: '2026jul22' } }),
    });
    expect(babelRow(wrapper, 'nodenorm')[2]).toContain('cell-differs');
    expect(babelRow(wrapper, 'nameres').join(' ')).not.toContain('cell-differs');
    expect(row(wrapper, 'nameres', 'Babel version').findAll('td')[2].text()).toBe('2026jul22');
  });

  it('links each service to the docs and /status URLs the generator built', () => {
    const wrapper = mountWith({
      exp: {
        ...target('2026jul22'),
        nodenorm_docs_url: 'https://nn.example/docs',
        nodenorm_status_url: 'https://nn.example/status',
        nameres_docs_url: 'https://nr-es.example/',
        nameres_status_url: 'https://nr-es.example/status',
      },
    });
    const links = (section) =>
      wrapper
        .find(`tbody tr.table-group[data-section="${section}"]`)
        .findAll('a')
        .map((a) => [a.text(), a.attributes('href')]);
    expect(links('nodenorm')).toEqual([['API', 'https://nn.example/docs']]);
    expect(links('nameres')).toEqual([['API', 'https://nr-es.example/']]);
    // /status is linked from the Status value itself.
    const statusLink = (section) => row(wrapper, section, 'Status').find('a');
    expect(statusLink('nodenorm').text()).toBe('running');
    expect(statusLink('nodenorm').attributes('href')).toBe('https://nn.example/status');
    expect(statusLink('nameres').attributes('href')).toBe('https://nr-es.example/status');
  });

  it('lists the Babel releases a NodeNorm serves', () => {
    const wrapper = mountWith({
      ci: target('2026jul22', { nodenorm: { babel_available_versions: ['2025sep1', '2026jul22'] } }),
      dev: target('2026jul22'),
    });
    const cells = row(wrapper, 'nodenorm', 'Babel releases served').findAll('td');
    expect(cells.map((td) => td.text())).toEqual(['2026jul22, 2025sep1', '—']);
    expect(cells[0].attributes('title')).toBe('2025sep1, 2026jul22');
    expect(cells[1].attributes('title')).toBeUndefined();
  });

  it('shortens a long list of Babel releases, keeping all of them in the tooltip', () => {
    // The cells don't wrap, so twenty names in one would push every other
    // environment off-screen.
    const releases = Array.from({ length: 20 }, (_, i) => `2025jan${i + 1}`);
    const wrapper = mountWith({
      ci: target('2026jul22', { nodenorm: { babel_available_versions: releases } }),
    });
    const [cell] = row(wrapper, 'nodenorm', 'Babel releases served').findAll('td');
    expect(cell.text()).toBe('2025jan20, 2025jan19, 2025jan18 +17 older');
    expect(cell.attributes('title')).toBe(releases.join(', '));
  });

  it('flags an Elasticsearch cluster with no nodes rather than hiding it', () => {
    const wrapper = mountWith({
      ci: target('2026jul22', { nodenorm: { elasticsearch: { nodes: 0 } } }),
      dev: target('2026jul22'),
    });
    const cells = row(wrapper, 'nodenorm', 'Elasticsearch').findAll('td');
    expect(cells.map((td) => td.text())).toEqual(['no nodes', '—']);
    expect(cells[0].classes()).toContain('cell-broken');
    expect(cells[1].classes()).not.toContain('cell-broken');
  });

  it('hides a row that no environment has a value for', () => {
    const wrapper = mountWith({
      exp: target('2026jul22', { nodenorm: { elasticsearch: { nodes: 3, versions: ['9.3.1'] } } }),
      dev: target('2026jul22', {
        nodenorm: { elasticsearch: { nodes: 3, versions: ['8.19.0', '9.3.1'] } },
      }),
    });
    const cells = row(wrapper, 'nodenorm', 'Elasticsearch').findAll('td');
    // dev is mid-upgrade, which the first node's version alone would hide.
    expect(cells.map((td) => td.text())).toEqual(['3 × 9.3.1', '3 × 8.19.0, 9.3.1']);
    // No environment reports a disk percentage, so that row is not shown at all.
    expect(row(wrapper, 'nodenorm', 'ES disk used')).toBeUndefined();
  });
});

describe('shared deployments', () => {
  function services(version, nn, nr) {
    return {
      ...target(version, { nameres: { babel_version: version } }),
      nodenorm_status_url: 'https://' + nn + '.example/status',
      nameres_status_url: 'https://' + nr + '.example/status',
    };
  }

  it('leaves a NodeNorm tie unshaded while counting both distinct NameRes deployments', () => {
    const wrapper = mountWith({
      dev: services('new', 'dev-nn', 'dev-nr'),
      ci: services('new', 'ci-nn', 'ci-nr'),
      'ci-nameres-es': services('new', 'ci-nn', 'ci-nr-es'),
      test: services('old', 'test-nn', 'test-nr'),
      prod: services('old', 'prod-nn', 'prod-nr'),
    });
    expect(babelRow(wrapper)).toHaveLength(5);
    expect(babelRow(wrapper).join(' ')).not.toContain('cell-differs');
    expect(babelRow(wrapper, 'nameres').map((c) => c.includes('cell-differs'))).toEqual([
      false, false, false, true, true,
    ]);
    expect(wrapper.text()).toContain('NodeNorm is shared by ci, ci-nameres-es');
  });

  it('does not break a tie with conflicting snapshots of the same deployment', () => {
    const wrapper = mountWith({
      ci: services('new', 'ci-nn', 'ci-nr'),
      branch: services('old', 'ci-nn', 'other-nr'),
      dev: services('new', 'dev-nn', 'dev-nr'),
      prod: services('old', 'prod-nn', 'prod-nr'),
    });
    expect(babelRow(wrapper).join(' ')).not.toContain('cell-differs');
  });

  it('shades both columns of a shared NameRes minority', () => {
    const wrapper = mountWith({
      dev: services('new', 'dev-nn', 'dev-nr'),
      ci: services('new', 'ci-nn', 'dev-nr'),
      test: services('old', 'test-nn', 'test-nr'),
      prod: services('old', 'prod-nn', 'prod-nr'),
    });
    expect(babelRow(wrapper, 'nameres').map((c) => c.includes('cell-differs'))).toEqual([
      true, true, false, false,
    ]);
    expect(babelRow(wrapper).join(' ')).not.toContain('cell-differs');
  });
});

describe('an even split', () => {
  it('shades nothing when no value has a majority', () => {
    // Half the environments on the new Babel version and half on the old is
    // what mid-promotion looks like. Picking a "majority" by Map insertion
    // order would shade three of six amber to say nothing at all.
    const wrapper = mountWith({
      exp: target('2025oct1'),
      dev: target('2025oct1'),
      ci: target('2025oct1'),
      test: target('2025sep1'),
      prod: target('2025sep1'),
      staging: target('2025sep1'),
    });

    expect(babelRow(wrapper).join(' ')).not.toContain('cell-differs');
  });
});

describe('an environment that reports nothing', () => {
  it('is not shaded as an odd one out', () => {
    // NameRes ES reports no babel_version. While the others disagree, its em
    // dash was shaded amber alongside the real minority.
    const wrapper = mountWith({
      exp: target('2026jul22', { nameres: { babel_version: '2026jul22' } }),
      dev: target('2026jul22', { nameres: { babel_version: '2026jul22' } }),
      prod: target('2025sep1', { nameres: { babel_version: '2025sep1' } }),
      'ci-nameres-es': target('2026jul22'),
    });
    const shaded = babelRow(wrapper, 'nameres').map((classes) => classes.includes('cell-differs'));
    expect(shaded).toEqual([false, false, true, false]);
  });
});

