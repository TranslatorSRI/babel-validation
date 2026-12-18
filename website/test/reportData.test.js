// The link builders turn untrusted report text into URLs, so they are the one
// piece of reportData.js worth testing directly.
import { describe, it, expect } from 'vitest';
import {
  expectationIssueLink,
  expectationMarker,
  expectationOf,
  expectationSummary,
  explorerLink,
  isInteresting,
  issueLink,
  issueResultKey,
  rowLabel,
  runLink,
} from '../src/reportData.js';

describe('link builders', () => {
  it('only links an issue id shaped like org/repo#N', () => {
    expect(issueLink({ issue: 'NCATSTranslator/Babel#71' })).toBe(
      'https://github.com/NCATSTranslator/Babel/issues/71'
    );
    for (const issue of ['evil/repo#1);drop', '../../etc#1', 'no-slash#1', 'a/b#x', undefined]) {
      expect(issueLink({ issue })).toBeNull();
    }
  });

  it('encodes query values into the Explorer link', () => {
    const link = explorerLink('nodenorm/t.py::x', { query_id: 'FOO:1&a#b', outcomes: { dev: {} } }, [
      'dev',
    ]);
    expect(link).toContain('curie=FOO%3A1%26a%23b');
    expect(link).not.toContain('#b');
  });

  it('only links a numeric run id', () => {
    expect(runLink('123')).toContain('/actions/runs/123');
    expect(runLink('1 2')).toBeNull();
    expect(runLink(undefined)).toBeNull();
  });
});

describe('row classification', () => {
  it('counts disagreement between environments as interesting', () => {
    expect(isInteresting({ outcomes: { dev: { o: 'passed' }, prod: { o: 'passed' } } })).toBe(false);
    expect(isInteresting({ outcomes: { dev: { o: 'passed' }, prod: { o: 'xfailed' } } })).toBe(true);
    expect(isInteresting({ outcomes: { dev: { o: 'failed' } } })).toBe(true);
  });

  it('never labels a blocklist row with its content', () => {
    const label = rowLabel('nameres/test_blocklist.py::test[entry47]', {
      kind: 'blocklist',
      query_label: 'a blocked term',
    });
    expect(label).toBe('blocklist entry (details withheld)');
  });
});

describe('expectations', () => {
  const entry = { expect: 'fail', reason: 'why', checked_on: '2026jul22' };

  it("gives a result's entry, and never a blocklist row's", () => {
    expect(expectationOf({ kind: 'gsheet', expectation: entry })).toBe(entry);
    expect(expectationOf({ kind: 'gsheet' })).toBeNull();
    // A generator regression must not put a reason beside a blocklist row.
    expect(expectationOf({ kind: 'blocklist', expectation: entry })).toBeNull();
  });

  it('rejects an entry whose expect is not pass or fail', () => {
    // "constructor" is on Object.prototype, so a raw index would find a label.
    for (const expect_ of ['constructor', 'toString', '', undefined, 1]) {
      expect(expectationOf({ kind: 'gsheet', expectation: { ...entry, expect: expect_ } })).toBeNull();
    }
    expect(expectationOf({ kind: 'gsheet', expectation: 'fail' })).toBeNull();
  });

  it('says in the marker what an entry overrides', () => {
    expect(expectationMarker({ kind: 'gsheet', expectation: entry })).toBe(
      'expected to fail: expectations.yaml overrides the sheet'
    );
    expect(expectationMarker({ kind: 'issue', expectation: { ...entry, expect: 'pass' } })).toBe(
      'expected to pass: expectations.yaml overrides the open issue'
    );
    expect(expectationMarker({ kind: 'issue', expectation: entry })).toBe(
      'expected to fail: expectations.yaml overrides the closed issue'
    );
    expect(expectationMarker({ kind: 'blocklist', expectation: entry })).toBeNull();
    expect(expectationMarker({ kind: 'gsheet' })).toBeNull();
  });

  it('links an issue only when the generator allowlisted it and it is shaped like one', () => {
    expect(expectationIssueLink({ issue: 'NCATSTranslator/Babel#12', issue_linked: true })).toBe(
      'https://github.com/NCATSTranslator/Babel/issues/12'
    );
    expect(expectationIssueLink({ issue: 'biothings/NodeNormalizationAPI#61' })).toBeNull();
    expect(expectationIssueLink({ issue: 'NCATSTranslator/Babel#12', issue_linked: 'true' })).toBeNull();
    expect(expectationIssueLink({ issue: 'evil/repo#1);drop', issue_linked: true })).toBeNull();
    expect(expectationIssueLink(null)).toBeNull();
  });

  it('finds the result that tests an issue, whatever the case of its id', () => {
    const results = {
      a: { kind: 'gsheet', issue: 'NCATSTranslator/Babel#900' },
      b: { kind: 'blocklist', issue: 'NCATSTranslator/Babel#900' },
      c: { kind: 'issue', issue: 'ncatstranslator/babel#900' },
    };
    expect(issueResultKey(results, 'NCATSTranslator/Babel#900')).toBe('c');
    expect(issueResultKey(results, 'NCATSTranslator/Babel#901')).toBeNull();
    expect(issueResultKey(results, undefined)).toBeNull();
  });

  it('summarises the section for the landing page', () => {
    const summary = expectationSummary({
      expectations: {
        issues: [
          { ...entry, expect: 'pass', issue: 'o/r#1' },
          { ...entry, issue: 'o/r#2' },
          { ...entry, expect: 'maybe', issue: 'o/r#3' },
        ],
        sheet_rows: [
          { ...entry, service: 'nameres', row: 5 },
          { ...entry, service: 'nameres', row: 6 },
          { ...entry, service: 'toString', row: 7 },
        ],
      },
    });
    expect(summary.heldOpen.map((e) => e.issue)).toEqual(['o/r#1']);
    expect(summary.closedFailing.map((e) => e.issue)).toEqual(['o/r#2']);
    // NodeNorm has no entries, so it is left out rather than shown as 0.
    expect(summary.sheetRows.map((s) => [s.key, s.count])).toEqual([['nameres', 2]]);
  });

  it('has no summary for a report made without the file', () => {
    expect(expectationSummary({})).toBeNull();
    expect(expectationSummary({ expectations: 'yes' })).toBeNull();
    expect(expectationSummary({ expectations: {} })).toEqual({
      heldOpen: [],
      closedFailing: [],
      sheetRows: [],
    });
  });
});

describe('row labels', () => {
  it('labels a sheet row by its number when it has neither a label nor an id', () => {
    expect(rowLabel('k', { kind: 'gsheet', row: 53 })).toBe('row 53');
    expect(rowLabel('k', { kind: 'gsheet', row: 53, query_label: '' })).toBe('row 53');
  });

  it('still puts the label after the row number when there is one', () => {
    expect(rowLabel('k', { kind: 'gsheet', row: 53, query_label: 'MONDO:1' })).toBe(
      'row 53: MONDO:1'
    );
    expect(rowLabel('k', { kind: 'gsheet', row: 7, query_id: 'CHEBI:2' })).toBe('row 7: CHEBI:2');
  });
});

