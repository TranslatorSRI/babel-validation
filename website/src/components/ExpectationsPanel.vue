<!--
  ExpectationsPanel.vue - the entries of tests/expectations.yaml on the landing
  page: the issues whose BabelTests are expected to do something other than
  their open or closed state says, each with its reason, and how many Google
  Sheet rows are overridden.

  An open issue with passing BabelTests is listed here so that it is not
  closed for that reason alone. Closing one means checking the whole issue,
  which is separate work.

  Reasons and issue ids are report text: {{ }} only, never v-html. An issue is
  linked only when the generator found its repository in the allowlist, and the
  URL is built from the id's parts in reportData.js. The sheet itself is never
  linked or identified: a row is a service and a row number.
-->
<script>
import {
  expectationIssueLink,
  expectationSummary,
  formatCount,
  issueResultKey,
} from '../reportData.js';

export default {
  props: {
    report: { type: Object, required: true },
    resultsUrl: { type: String, required: true },
  },
  computed: {
    summary() {
      return expectationSummary(this.report);
    },
    // The two lists of issues, each with the sentence that says what to do
    // (and what not to do) about the issues in it.
    groups() {
      if (!this.summary) return [];
      return [
        {
          key: 'held-open',
          heading: 'Open issues whose BabelTests pass',
          advice:
            'Held open on purpose. Each is waiting for someone to verify the whole issue, ' +
            'not only the tests in it, and then close it. Do not close one just because ' +
            'its tests pass.',
          entries: this.summary.heldOpen,
        },
        {
          key: 'closed-failing',
          heading: 'Closed issues whose BabelTests are expected to fail',
          advice:
            'Closed, but the fix has not reached what the environments serve. The reason ' +
            'says what each is waiting for, and its entry is deleted once its tests pass.',
          entries: this.summary.closedFailing,
        },
      ].filter((group) => group.entries.length);
    },
    hasEntries() {
      return this.groups.length > 0 || (this.summary?.sheetRows.length ?? 0) > 0;
    },
  },
  methods: {
    formatCount,
    expectationIssueLink,
    resultsLink(params) {
      return `${this.resultsUrl}?${new URLSearchParams(params).toString()}`;
    },
    // The results page with this issue's test pinned and expanded, or null if
    // this run has no result for it.
    issueResultsLink(entry) {
      return issueResultKey(this.report.results, entry.issue)
        ? this.resultsLink({ all: '1', issue: entry.issue })
        : null;
    },
    sheetRowsLink(service) {
      // The service's tests all sit under one directory, which the results
      // page's search matches against a test's key.
      return this.resultsLink({ all: '1', exp: '1', kinds: 'gsheet', q: service.keyPrefix });
    },
  },
};
</script>

<template>
  <div v-if="hasEntries" class="card mb-4">
    <div class="card-header d-flex justify-content-between align-items-center flex-wrap gap-2">
      <span>
        Overridden expectations
        <span class="fw-normal text-body-secondary">
          — tests expected to do something other than their issue or sheet row says
        </span>
      </span>
      <a class="btn btn-sm btn-outline-secondary" :href="resultsLink({ all: '1', exp: '1' })">
        Show these tests →
      </a>
    </div>
    <div class="table-responsive">
      <!-- stack-on-phone: see theme.css. The reason is the point of this table. -->
      <table class="table table-dense align-middle stack-on-phone mb-0">
        <tbody>
          <template v-for="group in groups" :key="group.key">
            <tr class="table-group">
              <th colspan="4">{{ group.heading }} ({{ formatCount(group.entries.length) }})</th>
            </tr>
            <tr>
              <td colspan="4" class="small text-body-secondary">{{ group.advice }}</td>
            </tr>
            <tr v-for="entry in group.entries" :key="entry.issue" :data-expectation="group.key">
              <td class="text-nowrap">
                <a v-if="expectationIssueLink(entry)" :href="expectationIssueLink(entry)">
                  {{ entry.issue }}
                </a>
                <span v-else>{{ entry.issue }}</span>
              </td>
              <td>{{ entry.reason }}</td>
              <td class="text-nowrap text-body-secondary">checked on {{ entry.checked_on }}</td>
              <td class="text-nowrap text-end">
                <a v-if="issueResultsLink(entry)" :href="issueResultsLink(entry)">test results</a>
                <span v-else class="text-body-secondary" title="This run has no result for this issue">
                  not run
                </span>
              </td>
            </tr>
          </template>
        </tbody>
      </table>
    </div>
    <div v-if="summary.sheetRows.length" class="card-body small">
      Babel Validation Google Sheet rows with an overridden expectation:
      <template v-for="(service, index) in summary.sheetRows" :key="service.key">
        <template v-if="index">, </template>
        <!-- On one line: a line break inside the link becomes an underlined space. -->
        <a :href="sheetRowsLink(service)" :data-expectation-rows="service.key">{{ formatCount(service.count) }} for {{ service.title }}</a>
      </template>. Each test shows its reason on the results page. The entries are in
      <code>tests/expectations.yaml</code>.
    </div>
  </div>
</template>
