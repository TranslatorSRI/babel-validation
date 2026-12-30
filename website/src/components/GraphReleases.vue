<!--
  GraphReleases.vue - every knowledge graph Retriever serves and the Babel
  release it was built on, a row per graph and a column per environment that has
  a Retriever. The counts behind the Environments table's Tier 0 and Tier 1 rows.

  Report values are untrusted: render them with {{ }} only, never v-html.
-->
<script>
import { GRAPH_TIERS, graphTier } from '../reportData.js';

export default {
  props: {
    targets: { type: Object, required: true },
    targetNames: { type: Array, required: true },
  },
  computed: {
    columns() {
      return this.targetNames.filter((t) => this.targets[t].graph_tiers);
    },
    rows() {
      return GRAPH_TIERS.flatMap(({ key, label }) => {
        // Maps, not objects: a graph's name is whatever its Retriever called it,
        // and "constructor" must not find Object.prototype.
        const byName = new Map();
        for (const target of this.columns) {
          for (const graph of graphTier(this.targets[target], key)?.graphs ?? []) {
            if (!byName.has(graph.name)) byName.set(graph.name, new Map());
            const cells = byName.get(graph.name);
            // A list, because two graphs in a tier can have the same name.
            cells.set(target, [...(cells.get(target) ?? []), graph]);
          }
        }
        return [...byName.entries()]
          .sort(([a], [b]) => a.localeCompare(b))
          .map(([name, cells]) => ({ key: `${key} ${name}`, tier: label, name, cells }));
      });
    },
  },
  methods: {
    title(graph) {
      return [
        graph.version && `version ${graph.version}`,
        graph.build_date && `built ${graph.build_date.slice(0, 10)}`,
        graph.biolink_version && `Biolink model ${graph.biolink_version}`,
      ]
        .filter(Boolean)
        .join(', ');
    },
  },
};
</script>

<template>
  <details v-if="rows.length" class="mt-3">
    <summary class="small text-body-secondary">All knowledge graphs</summary>
    <table class="table table-dense table-bordered w-auto align-middle mt-2 mb-0">
      <thead>
        <tr>
          <th>Tier</th>
          <th>Graph</th>
          <th v-for="target in columns" :key="target" class="text-center">{{ target }}</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="row.key">
          <td class="text-nowrap small text-body-secondary">{{ row.tier }}</td>
          <th class="text-nowrap fw-normal text-body-secondary font-monospace small">{{ row.name }}</th>
          <td v-for="target in columns" :key="target" class="text-center text-nowrap small">
            <div
              v-for="(graph, index) in row.cells.get(target) ?? []"
              :key="index"
              :title="title(graph)"
              :class="{ 'text-danger': !graph.babel_version }"
            >
              {{ graph.babel_version ?? 'unreadable' }}
            </div>
            <template v-if="!row.cells.has(target)">—</template>
          </td>
        </tr>
      </tbody>
    </table>
  </details>
</template>
