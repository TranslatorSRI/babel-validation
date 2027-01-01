/*
  reportData.js - everything about report.json that is not rendering: how to
  fetch it, how to label a row, which rows are worth looking at, and how to
  build the outbound links.

  Everything here ultimately comes from untrusted input (GitHub issue bodies,
  Google Sheet cells, service responses). The generator escapes and validates it
  server-side; components must still render it as text via {{ }} interpolation
  only - no v-html anywhere - and links must be constructed from validated parts
  as they are below, never taken verbatim from report text. The Google Sheet IDs
  and links to the sheets must never appear on this site.

  Not in a lib/ subdirectory: the root .gitignore's Python-template `lib/`
  pattern silently swallows any directory of that name.
*/

export const KIND_ORDER = { issue: 0, gsheet: 1, other: 2, blocklist: 3 };

export const KIND_HEADINGS = {
  issue: 'GitHub issues',
  gsheet: 'Babel Validation Google Sheet',
  other: 'Other tests',
  blocklist: 'Blocklist',
};

// What the filter bar calls the tests of one kind when it shows no other.
export const KIND_NOUNS = {
  issue: 'GitHub issue tests',
  gsheet: 'Google Sheet tests',
  other: 'other tests',
  blocklist: 'blocklist tests',
};

export const ALL_KINDS = ['issue', 'gsheet', 'other', 'blocklist'];

export const ALL_OUTCOMES = [
  'passed',
  'failed',
  'xfailed',
  'xpassed',
  'skipped',
  'error',
];

export const OUTCOME_LABELS = {
  passed: 'pass',
  failed: 'FAIL',
  xfailed: 'xfail',
  xpassed: 'XPASS',
  skipped: 'skip',
  error: 'ERR',
};

// One character per outcome, so a row's behaviour across every environment fits
// in a short string: "pppppF" is "passes everywhere except prod". Compact
// enough for a URL, and the alphabet is closed, so ?sig= can be validated.
export const OUTCOME_CODES = {
  passed: 'p',
  failed: 'F',
  xfailed: 'x',
  xpassed: 'X',
  skipped: 's',
  error: 'E',
};

export const SIGNATURE_PATTERN = /^[pFxXsE-]{1,32}$/;

export function signature(result, targetNames) {
  return targetNames
    .map((target) => OUTCOME_CODES[result.outcomes[target]?.o] ?? '-')
    .join('');
}

// Rendering thousands of all-passing rows at once freezes the browser, so the
// matrix is paginated. The default page size is large enough that the
// interesting rows normally fit on one page.
export const DEFAULT_PAGE_SIZE = 100;
export const PAGE_SIZES = [25, 100, 500];

export function formatCount(value) {
  return typeof value === 'number' ? value.toLocaleString('en-US') : null;
}

// The Environments table: one section per service, each a header row of docs
// and /status links followed by one row per /status value. Adding a row here is
// all it takes to show a new one. `value` receives one entry of report.targets;
// null renders as an em dash, and a row that is null in every environment is
// hidden. `title` may return a tooltip for the cell, for a value shortened to
// keep the table narrow. `href` may return a generator-validated URL to link
// the value to. The section's `docsUrl` and each service's
// `<service>_status_url` are built by the generator from targets.ini, so they
// are safe to link.
//
// `compare` marks the rows where environments are *supposed* to agree, and so
// where a minority value is a finding. Record counts, index sizes and latencies
// differ between environments by nature; shading them made every row amber and
// taught the reader to ignore the colour.
//
// NodeNorm and NameRes each get their own Babel version and Biolink model rows
// because they are loaded separately and can be on different releases.
const RELEASES_SHOWN = 3;
const dateOnly = (iso) => (typeof iso === 'string' ? iso.slice(0, 10) : null);
const millis = (ms) => (ms == null ? null : `${formatCount(ms)} ms`);

function commonRows(service) {
  const status = (t) => t[`${service}_status`];
  return [
    {
      label: 'Status',
      value: (t) => status(t).error ?? status(t).status,
      // The full /status response, of which this table shows a whitelisted
      // part. Linked on an error too: that's when the raw response helps most.
      href: (t) => t[`${service}_status_url`],
      danger: (t) => Boolean(status(t).error),
      compare: true,
    },
    {
      label: 'Babel version',
      value: (t) => status(t).babel_version,
      href: (t) => status(t).babel_version_url,
      compare: true,
    },
    {
      label: 'Biolink model',
      value: (t) => status(t).biolink_version,
      compare: true,
    },
  ];
}

export const STATUS_SECTIONS = [
  {
    key: 'nodenorm',
    title: 'NodeNorm',
    docsUrl: (t) => t.nodenorm_docs_url,
    rows: [
      ...commonRows('nodenorm'),
      // Not compared: NodeNorm Redis (2.x) and NodeNorm ES (1.x) are separate
      // codebases, so their version numbers say nothing about each other.
      { label: 'Version', value: (t) => t.nodenorm_status.version },
      { label: 'Backend', value: (t) => t.nodenorm_backend },
      {
        // NodeNorm ES from 1.2.0 can serve several Babel releases, picked per
        // request; the Babel version row above is its default. The generator
        // keeps up to 50, oldest first, and the cells don't wrap, so a long
        // list would push every other environment off-screen: the cell shows
        // the newest few and the tooltip lists them all.
        label: 'Babel releases served',
        value: (t) => {
          const releases = t.nodenorm_status.babel_available_versions;
          if (!releases?.length) return null;
          const newest = releases.slice(-RELEASES_SHOWN).reverse().join(', ');
          const older = releases.length - RELEASES_SHOWN;
          return older > 0 ? `${newest} +${older} older` : newest;
        },
        title: (t) => t.nodenorm_status.babel_available_versions?.join(', ') || null,
      },
      {
        label: 'Records',
        value: (t) => formatCount(t.nodenorm_status.databases?.eq_id_to_id_db?.count),
      },
      {
        label: 'Redis memory',
        value: (t) => t.nodenorm_status.databases?.eq_id_to_id_db?.used_memory_rss_human,
      },
      {
        label: 'Elasticsearch',
        value: (t) => {
          const es = t.nodenorm_status.elasticsearch;
          // == null, not falsy: a cluster reporting no nodes is the state this
          // row most needs to show, not missing data.
          if (es?.nodes == null) return null;
          if (es.nodes === 0) return 'no nodes';
          // Several versions mean a cluster mid-upgrade.
          return `${es.nodes} × ${es.versions?.join(', ') || '?'}`;
        },
        danger: (t) => t.nodenorm_status.elasticsearch?.nodes === 0,
      },
      {
        label: 'ES disk used',
        value: (t) => {
          const pct = t.nodenorm_status.elasticsearch?.max_disk_used_percent;
          return pct == null ? null : `${pct}%`;
        },
      },
      { label: '/status time', value: (t) => millis(t.nodenorm_status.response_ms) },
    ],
  },
  {
    key: 'nameres',
    title: 'NameRes',
    docsUrl: (t) => t.nameres_docs_url,
    rows: [
      ...commonRows('nameres'),
      // Not compared, for the same reason as NodeNorm's: NameRes Solr and NameRes
      // ES are separate codebases with unrelated version numbers.
      { label: 'Version', value: (t) => t.nameres_status.nameres_version },
      { label: 'Backend', value: (t) => t.nameres_backend },
      {
        label: 'Documents',
        value: (t) => formatCount(t.nameres_status.index?.numDocs),
      },
      {
        label: 'Index size',
        value: (t) => t.nameres_status.index?.size,
      },
      {
        label: 'Index last modified',
        value: (t) => dateOnly(t.nameres_status.index?.lastModified),
      },
      { label: 'Index up since', value: (t) => dateOnly(t.nameres_status.index?.startTime) },
      {
        label: 'p95 latency',
        value: (t) => millis(t.nameres_status.recent_queries?.p95_ms),
      },
      { label: '/status time', value: (t) => millis(t.nameres_status.response_ms) },
    ],
  },
];

// --- Loading -------------------------------------------------------------

// Fetched whole on both pages: report.json is ~1.8 MB. No sessionStorage memo,
// because there is nothing to fix — GitHub Pages serves it with
// `cache-control: max-age=600` (measured 2026-08-31), so a navigation between
// the Dashboard and Results inside ten minutes is served from the browser cache
// and never reaches the network. Re-measure before adding one.
export async function fetchReport(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return await response.json();
}

export async function fetchHistory(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  const text = await response.text();
  return text
    .split('\n')
    .filter((line) => line.trim())
    .map((line) => {
      // Per line, not over the whole file: a truncated last line — a partial
      // CDN response, a deploy interrupted mid-write — must cost one run, not
      // the entire page.
      try {
        return JSON.parse(line);
      } catch {
        return null;
      }
    })
    .filter((run) => run && typeof run === 'object')
    .reverse();
}

// --- Rows ----------------------------------------------------------------

// A row is worth looking at if something failed anywhere, or if the
// environments disagree - which is the signal this dashboard exists for.
export function isInteresting(result) {
  const outcomes = Object.values(result.outcomes).map((cell) => cell.o);
  if (outcomes.some((o) => o === 'failed' || o === 'xpassed' || o === 'error')) {
    return true;
  }
  return new Set(outcomes).size > 1;
}

export function rowLabel(key, result) {
  if (result.kind === 'gsheet') {
    // A sheet row can carry neither a label nor an ID, and rendered as "row 53:"
    // trailing off into nothing. The row number is the whole label in that case.
    const label = result.query_label || result.query_id;
    return label ? `row ${result.row}: ${label}` : `row ${result.row}`;
  }
  if (result.kind === 'issue') return result.issue;
  if (result.kind === 'blocklist') return 'blocklist entry (details withheld)';
  // Trim the test-file path down to module::test[param].
  return key.replace(/^.*\//, '');
}

// --- Link construction, from validated parts only. -----------------------
// The regexes and the encodeURIComponent calls below are the security
// boundary, not style. Do not tidy them.

export function issueLink(result) {
  // result.issue was validated against the repository allowlist by the generator.
  const match = /^([A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+)#([0-9]+)$/.exec(result.issue ?? '');
  if (!match) return null;
  return `https://github.com/${match[1]}/issues/${match[2]}`;
}

// --- tests/expectations.yaml ----------------------------------------------
// The generator copies the file's entries into the report: every entry under
// report.expectations, and the one that applies to a result as its
// `expectation`. An entry says a test is expected to do something other than
// its own source says (an open issue whose BabelTests pass, a sheet row whose
// cell says otherwise) and gives the reason.

export const EXPECT_LABELS = { pass: 'expected to pass', fail: 'expected to fail' };

// The services a sheet row entry can be for, in the order the page lists them,
// with the directory prefix every test key of that service starts with.
export const EXPECTATION_SERVICES = [
  { key: 'nodenorm', title: 'NodeNorm', keyPrefix: 'nodenorm/' },
  { key: 'nameres', title: 'NameRes', keyPrefix: 'nameres/' },
];

function isEntry(entry) {
  // hasOwn, not a raw index: `expect` is report text, and "constructor" would
  // otherwise find an Object.prototype member and pass for a label.
  return (
    !!entry &&
    typeof entry === 'object' &&
    typeof entry.expect === 'string' &&
    Object.hasOwn(EXPECT_LABELS, entry.expect)
  );
}

// A result's entry, or null. Never for a blocklist row, whatever the report
// carries: nothing describes one.
export function expectationOf(result) {
  if (!result || result.kind === 'blocklist') return null;
  return isEntry(result.expectation) ? result.expectation : null;
}

// The short marker beside an overridden test on /results/: what the entry
// expects, and what it overrides. The generator attaches an issue's entry only
// where it goes against the issue's state, so an entry expecting a pass is on
// an open issue and one expecting a failure on a closed one.
export function expectationMarker(result) {
  const entry = expectationOf(result);
  if (!entry) return null;
  const overridden =
    result.kind === 'issue'
      ? `the ${entry.expect === 'pass' ? 'open' : 'closed'} issue`
      : result.kind === 'gsheet'
        ? 'the sheet'
        : 'its test';
  return `${EXPECT_LABELS[entry.expect]}: expectations.yaml overrides ${overridden}`;
}

// The link to the issue an entry names, or null. The generator shows an issue
// in any repository as text, and sets issue_linked only for one in the
// repository allowlist; the URL is still built here, from the id's parts.
export function expectationIssueLink(entry) {
  return entry?.issue_linked === true ? issueLink(entry) : null;
}

// The key of the result that tests an issue, or null if this run has none.
// Issue ids are compared without case, as the generator matches them.
export function issueResultKey(results, issue) {
  if (typeof issue !== 'string') return null;
  const wanted = issue.toLowerCase();
  for (const [key, result] of Object.entries(results ?? {})) {
    if (result.kind === 'issue' && typeof result.issue === 'string') {
      if (result.issue.toLowerCase() === wanted) return key;
    }
  }
  return null;
}

// --- GitHub issue tests ----------------------------------------------------
// An issue passes or fails as a whole, and what that means depends on whether
// the issue is open. Readers arrive at these rows from outside the project, so
// they get words where the other rows have pytest's outcome names. The filters
// and the URL keep pytest's names for every kind.

// "open" or "closed" when the run tested it, or null for a report made before
// the run recorded it.
export function issueState(result) {
  return result?.kind === 'issue' && ['open', 'closed'].includes(result.state)
    ? result.state
    : null;
}

// Whether the issue's tests are expected to fail: an open issue's are, unless
// its entry in tests/expectations.yaml says otherwise. Null if it isn't known.
function issueExpectedToFail(result) {
  const entry = expectationOf(result);
  if (entry) return entry.expect === 'fail';
  const state = issueState(result);
  return state ? state === 'open' : null;
}

// The badge for one outcome of a result.
export function outcomeLabel(result, outcome) {
  if (result.kind === 'issue') {
    if (outcome === 'xpassed') return 'now passes';
    if (outcome === 'xfailed') {
      if (issueState(result) === 'open') return 'known bug';
      if (issueState(result) === 'closed') return 'fix pending';
    }
  }
  return OUTCOME_LABELS[outcome];
}

// A sentence saying what one outcome of an issue test means, or null where
// there is nothing to add to the badge.
export function issueOutcomeMeaning(result, outcome) {
  const state = issueState(result);
  if (!state) return null;
  const expectedToFail = issueExpectedToFail(result);
  switch (outcome) {
    case 'xfailed':
      return state === 'open'
        ? 'The issue is open and at least one of its tests fails, as expected.'
        : 'The issue is closed but at least one of its tests still fails, for the reason given below.';
    case 'xpassed':
      return state === 'open'
        ? 'Every test passes although the issue is open. It may be fixed, which someone has to check before closing it.'
        : 'Every test passes now, so the fix has arrived and the entry saying otherwise can be deleted.';
    case 'passed':
      return state === 'open'
        ? 'Every test passes. The issue is still open for the reason given below.'
        : 'The issue is closed and every test passes.';
    case 'failed':
    case 'error':
      if (expectedToFail) {
        return 'The tests could not all be run, because of an outage or a mistake in one of them.';
      }
      return state === 'open'
        ? 'At least one test fails or could not be run, although all of them were expected to pass.'
        : 'The issue is closed but at least one test fails or could not be run. The fix may not have reached this environment, or the problem may be back.';
    default:
      return null;
  }
}

// What an issue's tests assert, as the generator published it: `total` counts
// them all, and `statements` may be fewer. An entry of any other shape is left
// out, and null means there is nothing to show.
export function issueAssertions(result) {
  const asserts = result?.kind === 'issue' ? result.asserts : null;
  if (!Array.isArray(asserts?.statements)) return null;
  const statements = asserts.statements
    .filter((statement) => typeof statement?.text === 'string')
    .map((statement) => ({
      text: statement.text,
      curies: (Array.isArray(statement.curies) ? statement.curies : []).filter(
        (curie) => typeof curie === 'string'
      ),
    }));
  if (!statements.length) return null;
  const total = Number.isInteger(asserts.total) ? asserts.total : 0;
  return { total: Math.max(total, statements.length), statements };
}

// Babel Explorer showing a statement's CURIEs side by side in the environments
// that ran the test, or null if it has none. Cut at 20, as a URL has a limit.
export function curiesExplorerLink(curies, result, targetNames) {
  if (!curies.length) return null;
  const params = curies.slice(0, 20).map((curie) => `curie=${encodeURIComponent(curie)}`);
  for (const target of targetNames) {
    if (Object.hasOwn(result.outcomes, target)) params.push(`target=${encodeURIComponent(target)}`);
  }
  return `https://translatorsri.github.io/babel-explorer/nodenorm/?${params.join('&')}`;
}

// Everything the search box looks through for one row, in lower case: what the
// row shows, and for an issue what its tests assert, so that a CURIE finds the
// issues that test it.
export function searchText(key, result) {
  const parts = [rowLabel(key, result), key, result.category ?? ''];
  if (result.kind === 'issue') {
    if (typeof result.title === 'string') parts.push(result.title);
    for (const { text, curies } of issueAssertions(result)?.statements ?? []) {
      parts.push(text, ...curies);
    }
  }
  return parts.join('\n').toLowerCase();
}

// What the landing page lists, or null for a report made without the file
// (one published before the generator read it). An entry that is not shaped
// like one is left out rather than rendered half-empty.
//   heldOpen: issues still open although their BabelTests pass (expect: pass)
//   closedFailing: closed issues whose BabelTests are expected to fail
//   sheetRows: per service, how many sheet rows have an entry
export function expectationSummary(report) {
  const section = report?.expectations;
  if (!section || typeof section !== 'object') return null;
  const issues = (Array.isArray(section.issues) ? section.issues : []).filter(isEntry);
  const rows = (Array.isArray(section.sheet_rows) ? section.sheet_rows : []).filter(isEntry);
  return {
    heldOpen: issues.filter((entry) => entry.expect === 'pass'),
    closedFailing: issues.filter((entry) => entry.expect === 'fail'),
    sheetRows: EXPECTATION_SERVICES.map((service) => ({
      ...service,
      count: rows.filter((entry) => entry.service === service.key).length,
    })).filter((service) => service.count),
  };
}

export function isNodeNorm(key) {
  return key.startsWith('nodenorm/') || key.startsWith('github_issues/');
}

export function serviceLinks(key, result, report, targetNames) {
  // Direct query links to each environment's service for this test's query.
  const links = [];
  for (const target of targetNames) {
    if (!(target in result.outcomes)) continue;
    const urls = report.targets[target];
    if (result.query_id && isNodeNorm(key) && urls.nodenorm_url) {
      links.push({
        label: `NodeNorm ${target}`,
        url: `${urls.nodenorm_url}get_normalized_nodes?curie=${encodeURIComponent(result.query_id)}`,
      });
    }
    if (result.query_label && key.startsWith('nameres/') && urls.nameres_url) {
      links.push({
        label: `NameRes ${target}`,
        url: `${urls.nameres_url}lookup?string=${encodeURIComponent(result.query_label)}`,
      });
    }
  }
  return links;
}

export function explorerLink(key, result, targetNames) {
  const targets = targetNames
    .filter((t) => t in result.outcomes)
    .map((t) => `target=${encodeURIComponent(t)}`)
    .join('&');
  if (result.query_id && isNodeNorm(key)) {
    return `https://translatorsri.github.io/babel-explorer/nodenorm/?curie=${encodeURIComponent(result.query_id)}&${targets}`;
  }
  if (result.query_label && key.startsWith('nameres/')) {
    const term = result.query_id
      ? `${result.query_label} [[${result.query_id}]]`
      : result.query_label;
    return `https://translatorsri.github.io/babel-explorer/nameres/?term=${encodeURIComponent(term)}&${targets}`;
  }
  return null;
}

export function runLink(runId) {
  if (!/^[0-9]+$/.test(runId ?? '')) return null;
  return `https://github.com/TranslatorSRI/babel-validation/actions/runs/${runId}`;
}
