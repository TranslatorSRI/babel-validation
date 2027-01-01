# GitHub issue tests

A bug report can carry its own test: assertions written in the issue's description, which this
repository finds and runs against every environment. The README's
[GitHub issue tests](../README.md#github-issue-tests) section introduces them, and
[`assertions/README.md`](../src/babel_validation/assertions/README.md) has the syntax, the assertion types
and the limits on what one issue may hold. This page is about running them.

```shell
$ uv run pytest tests/github_issues --target dev                       # every issue carrying assertions
$ uv run pytest tests/github_issues --target dev --issue 'org/repo#42' # just one (also 'repo#42' or '42')
```

The repositories searched are listed under `Repositories` in the `[DEFAULT]` section of
[`tests/targets.ini`](../tests/targets.ini). `--issue` resolves only within them, so a run can never be
pointed at assertions from somewhere else.

## What the outcomes mean

An open issue is expected to fail, and a closed one to pass:

| | The assertions all pass | An assertion fails |
| --- | --- | --- |
| **Open issue** | `XPASS`, reported as a failure: it may be ready to close | `xfail`: still broken, as expected |
| **Closed issue** | `pass` | `FAIL`: the fix isn't in this environment, or the problem is back |

An issue passes or fails as a whole. Where `ci` does something else for a known reason, an entry in
[`tests/expectations.yaml`](../tests/expectations.yaml) says so ([After a Babel release](./release-triage.md)).
Passing assertions don't show that a whole issue is fixed, so an issue is never closed for that alone.

## The GitHub token

These tests need a `GITHUB_TOKEN`, in the environment or in a `.env` file. Without one they
**skip rather than fail**, so a run can look green having tested nothing. Generate a
[personal access token](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens);
inside a GitHub Action, use the
[automatic `GITHUB_TOKEN`](https://docs.github.com/en/actions/security-for-github-actions/security-guides/automatic-token-authentication)
instead.

The token is not needed for authentication as such — every repository we scan is public, and
both the single-issue and search endpoints answer unauthenticated requests. It is needed for
the [rate limits](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api):

| | Unauthenticated | With a token |
| --- | --- | --- |
| Core | 60 / hour, **per IP** | 5,000 / hour |
| [Search](https://docs.github.com/en/rest/search/search) | 10 / minute | 30 / minute |

Discovery is search-bound, not core-bound: two searches per configured repository (one per
trigger keyword, plus a request per extra page of results), and then no core request at all,
because a search result already carries the issue `body` and `html_url` the harness needs.
So scanning every configured repository costs no core requests.

Core requests are spent re-hydrating issues one at a time, which happens whenever the cached
ID list is reused instead of the search being repeated — notably in every `pytest-xdist`
worker after the first. That path costs one request per issue per worker, so an
unauthenticated run would exhaust the 60/hour core budget well before finishing.

`GET /rate_limit` reports what is left without itself counting against the limit
([docs](https://docs.github.com/en/rest/rate-limit/rate-limit)). Note that the search window
resets every 60 seconds, so its counter is often back at zero by the time you look:

```shell
$ curl -s -H "Authorization: Bearer $GITHUB_TOKEN" https://api.github.com/rate_limit
```
