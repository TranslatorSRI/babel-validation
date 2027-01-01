// ?issue=org/repo#N on the results page: the link to one issue's results.
import { describe, it, expect } from 'vitest';
import { flushPromises } from '@vue/test-utils';
import { FIXED, OPEN, keyOf, mountAt } from './issueReport.js';

const query = () => new URLSearchParams(window.location.search);

describe('?issue=', () => {
  it('opens the issue, whatever its case, and stays in the URL in place of ?test=', async () => {
    const wrapper = await mountAt('/?issue=ncatstranslator%2Fbabel%23101');
    expect(wrapper.vm.expandedKey).toBe(keyOf(FIXED));
    // It passes everywhere, so the default filter hides it: it is pinned.
    expect(wrapper.vm.rows[0]).toMatchObject({ key: keyOf(FIXED), pinned: true });
    await flushPromises();
    expect(query().get('issue')).toBe(FIXED);
    expect(query().has('test')).toBe(false);
  });

  it('matches the whole issue, not the start of its number', async () => {
    const wrapper = await mountAt('/?issue=NCATSTranslator%2FBabel%2310');
    expect(wrapper.vm.expandedKey).toBeNull();
    expect(wrapper.find('[data-unknown-issue]').text()).toContain('NCATSTranslator/Babel#10.');
  });

  it('says so for an unknown issue, as text, until the reader opens a row', async () => {
    for (const value of ['constructor', '<img src=x>']) {
      const wrapper = await mountAt(`/?issue=${encodeURIComponent(value)}`);
      expect(wrapper.find('[data-unknown-issue]').text()).toContain(value);
      expect(wrapper.find('[data-unknown-issue] img').exists()).toBe(false);
      await wrapper.find('tr[role="button"]').trigger('click');
      expect(wrapper.find('[data-unknown-issue]').exists()).toBe(false);
    }
  });

  it('still opens an old ?test= link, and keeps ?test= for other tests', async () => {
    const sheetRow = 'nodenorm/test_nodenorm_from_gsheet.py::test_normalization[row=1]';
    const old = await mountAt(`/?test=${encodeURIComponent(keyOf(OPEN))}`);
    expect(old.vm.expandedKey).toBe(keyOf(OPEN));
    const wrapper = await mountAt(`/?all=1`);
    wrapper.vm.toggleExpanded(sheetRow);
    await flushPromises();
    expect(query().get('test')).toBe(sheetRow);
    expect(query().has('issue')).toBe(false);
  });
});
