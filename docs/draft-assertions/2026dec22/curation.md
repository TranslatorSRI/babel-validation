# What reading the assertions one by one has shown so far (2026-12-31)

This summarises the maintainer's verdicts in [`review.csv`](./review.csv) as they stood on 2026-12-31, partway through.
[The README](./README.md) describes the run they are about: Claude Opus 5.5 and Claude Sonnet 5.5 each drafted BabelTest
assertions from 44 bug reports, seeing only the original report, and one row of `review.csv` is one separate
statement that the maintainer or a model made. The counts come from the command below, or from filtering `review.csv`.

```shell
$ uv run python -m babel_validation.tools.review_drafts score docs/draft-assertions/2026dec22/review.csv
```

## In short

- **What the models wrote was nearly always supported.** Of the statements that the maintainer read one by one, 23 of
  Opus's 25 and all 22 of Sonnet's were supported by something on the issue, leaving out five marked `unsure`. None was judged false: the other two are good
  tests that have nothing to do with that report.
- **The models drafted what the report says, and the maintainer tested what the investigation found.** Only 11 of the
  maintainer's own 41 follow from the original report, but 34 of 41 are supported once comments and later text count.
- **A missing identifier is a good warning sign.** Where the original report has every identifier in a statement, 38 of
  42 were a plain `yes`. Where it lacks one, 3 of 42 were.
- **Following the report is not the same as being right.** On Babel#70 both models asked for what the reporter
  wanted, and the maintainer had decided the opposite.

So a model can draft a report's assertions well enough to be worth a maintainer's review, but cannot replace the
investigation from a report alone.

## What was judged

| | Rows |
|---|---:|
| Read one by one, on 11 issues | 84 |
| Marked `yes` by a rule: the maintainer and at least one model both made the statement | 76 |
| Not reviewed yet | 128 |
| **All, on 44 issues** | **288** |

Every row is answered for 20 of the 44 issues, including all four about the Name Resolver.

The question was "does this follow from the report?" The 84 rows read one by one were answered:

| Answer | Rows | Meaning |
|---|---:|---|
| `yes` | 41 | It follows from the original report |
| `yes, from comment` | 15 | A comment on the issue supports it |
| `yes for full text, but not the original report` | 12 | Text added to the issue later supports it |
| `opposite, might be right` | 3 | The reporter asked for the opposite |
| `no` | 6 | Nothing on the issue supports it, or it is wrong |
| `unsure` | 7 | |

## How each writer did

*Usable* is how many of a writer's statements follow from the original report. *Supported* also counts those that a comment or
later text supports. *Complete* is how many of all the statements that follow from the report the writer made. `unsure`
is left out.

| | Usable, read one by one | Supported, read one by one | Usable, with the rule's rows | Complete |
|---|---:|---:|---:|---:|
| Opus | 20/25 (80%) | 23/25 (92%) | 93/98 (95%) | 103/117 (88%) |
| Sonnet | 21/22 (95%) | 22/22 (100%) | 66/67 (99%) | 76/117 (65%) |
| Maintainer | 11/41 (27%) | 34/41 (83%) | 87/117 (74%) | 99/117 (85%) |

- The rows read one by one leave out every statement that a model shares with the maintainer, so they are the harder
  ones. The rule's rows were assumed right, so the columns that include them flatter everyone. The truth is probably in between.
- Sonnet's completeness is low mainly because of one report: it drafted nothing for Babel#580, which has 25 identifiers.
  Averaged by issue, it is 82%, and Opus's is 84%.
- The maintainer's low *usable* is no fault in those assertions. They came from investigating.

### Statements that only a model wrote

97 of the 288 statements were written by a model and not by the maintainer: Opus wrote 76 of them and Sonnet 55, 34 of
those in common. The maintainer has read 40 of the 97, on 9 issues, and **30 of those 40 follow from the original report**:

| Answer | Rows |
|---|---:|
| `yes` | 30 |
| `yes, from comment` | 3 |
| `yes for full text, but not the original report` | 1 |
| `no` | 2 |
| `unsure` | 4 |
| Not reviewed yet | 57 |

These are the rows of `review.csv` where `maintainer` is not `yes` and `opus` or `sonnet` is. Not all of them are new: 12 of the 30
are marked `implied` for the maintainer, because they must hold if what the maintainer did write holds.

## What the maintainer noticed

- **Models fill gaps from their own knowledge.** Babel#101 names no identifiers, so both models supplied ChEBI roles. For
  "type 1 diabetes" (NameResolution#140) both supplied the right MONDO identifier, which the report does not give.
- **Some good tests belong to no report.** Three statements were `no` with the note that they would be good
  assertions anyway.
- **The review also checks the maintainer.** Two of the maintainer's assertions on Babel#101 had the wrong type (they
  should have been `biolink:ChemicalRole`), and are no longer on the issue. One on NameResolution#95 was an extrapolation.
- **Some questions have two defensible answers.** "Rats" could be the genus *Rattus* or the species *Rattus norvegicus*.
- **Much of the reading was repetition.** 13 of the 84 rows were noted as redundant with a broader one.

## What this does not show

- The rows are not a random sample. They are the first issues in the file and the four about the Name Resolver, and 31 of
  the 84 are about Babel#101 alone.
- One person judged each row once. They could see who wrote it, whether it passes and which identifiers the report
  lacks, any of which may have swayed the answer.
- Each model ran once. The reports are public, so either model may have seen the answers in training.
- Most of the maintainer's assertions were themselves drafted with a coding agent.

## What to change in the next run

1. **Ask two questions instead of one.** 30 of the 84 answers did not fit `yes`, `no` or `unsure`, because one column was
   asked two things. `follows_from_report` (yes, no, unsure) measures how well a model read the report. A second column, `use`, says what
   the assertion is good for: `issue` (it tests this problem, wherever it came from), `project` (worth having, but about
   something else), `no` or `unsure`. A third column isn't needed, because an assertion that is good for the issue is good for the
   project too.
2. **Show a statement once, under the broadest one that implies it.** If A, B and C are one thing, then so are A and C. 67 of
   the 288 rows say no more than another row about the same issue, so this leaves 221. A `yes` would carry down to the narrower
   statements, recorded as carried and not as read: in all 17 cases so far where the broader row was a `yes` and the
   narrower one was read, that was a `yes` too. Any other answer would not carry down, because a group can be wrong when one pair
   in it is right.
3. **Give the same statement with and without conflation one row**, saying who wrote which, with room to say if the
   answer differs. These do not imply each other in both directions, so step 2 does not catch them all. Both steps together leave 210 rows.
4. **Limit the rule to statements whose identifiers are all in the report.** Four of its 76 rows have one that is not
   (Babel#101, Babel#407, Babel#553 and NameResolution#127). On Babel#407, the same statement without conflation was then read
   and found not to follow from the original report.
5. **Try giving the models the comments too**, as a separate run, because 15 statements were supported only there. Leave
   out any made after the assertions were added, and any by the maintainer that give the answer.
