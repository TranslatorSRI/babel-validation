# What reading the assertions one by one has shown so far (2026-12-31)

This summarises the maintainer's verdicts in [`review.csv`](./review.csv) as they stood on 2026-12-31, with 219 of the 288 rows
answered.
[The README](./README.md) describes the run they are about: Claude Opus 5.5 and Claude Sonnet 5.5 each drafted BabelTest
assertions from 44 bug reports, seeing only the original report, and one row of `review.csv` is one separate
statement that the maintainer or a model made. The counts come from the command below, or from filtering `review.csv`.

```shell
$ uv run python -m babel_validation.tools.review_drafts score docs/draft-assertions/2026dec22/review.csv
```

## In short

- **Most of what the models wrote was supported, and Opus's extra statements less often than Sonnet's.** Of the
  statements that the maintainer read one by one, leaving out those marked `unsure`, something on the issue supported 38
  of Opus's 47 (81%) and 38 of Sonnet's 40 (95%).
- **Opus's other nine went wrong in three ways.** Six add something the report does not have: two are good tests of
  something else, and four use an identifier that Opus supplied itself. One
  gives a type that nobody mentioned. The last two, which Sonnet also made, ask for what the reporter wanted where the maintainers had decided the opposite.
- **The models drafted what the report says, and the maintainer tested what the investigation found.** Only 24 of the
  maintainer's own 71 follow from the original report, but 64 of 71 are supported once comments and later text count.
- **A missing identifier is a good warning sign.** Where the original report has every identifier in a statement, 69 of
  78 were a plain `yes`. Where it lacks one, 6 of 65 were. For the statements that only a model wrote, it was 49 of 52 and 2 of 17.
- **Following the report is not the same as being right.** On Babel#70, Babel#547 and Babel#558 both models asked for what
  the reporter wanted, and the maintainers had decided the opposite.

So a model can draft a report's assertions well enough to be worth a maintainer's review, but cannot replace the
investigation from a report alone.

## What was judged

| | Rows |
|---|---:|
| Read one by one, on 28 issues | 143 |
| Marked `yes` by a rule: the maintainer and at least one model both made the statement | 76 |
| Not reviewed yet | 69 |
| **All, on 44 issues** | **288** |

Every row is answered for 37 of the 44 issues, including all four about the Name Resolver. The other seven are Babel#581,
Babel#595, Babel#637, Babel#708, Babel#1165, Babel#1169 and Babel#1215.

The question was "does this follow from the report?" The 143 rows read one by one were answered:

| Answer | Rows | Meaning |
|---|---:|---|
| `yes` | 75 | It follows from the original report |
| `yes, from comment` | 30 | A comment on the issue supports it |
| `yes for full text, but not the original report` | 15 | Text added to the issue later supports it |
| `opposite, might be right` | 4 | The reporter asked for the opposite |
| `no` | 12 | Nothing on the issue supports it, or it is wrong |
| `unsure` | 7 | |

One `no` is of another kind. On Babel#558 both models asked for the merge that the reporter wanted, and the maintainers decided
to keep the two apart. The maintainer judged the statement accurate to the original report but wrong as a test, and with
only one column to answer in, marked it `no`. Babel#547 has the same situation, marked
`opposite, might be right`. Neither answer counts as usable or as supported.

## How each writer did

*Usable* is how many of a writer's statements follow from the original report. *Supported* also counts those that a comment or
later text supports. *Complete* is how many of all the statements that follow from the report the writer made. `unsure`
is left out.

| | Usable, read one by one | Supported, read one by one | Usable, with the rule's rows | Complete |
|---|---:|---:|---:|---:|
| Opus | 34/47 (72%) | 38/47 (81%) | 107/120 (89%) | 122/151 (81%) |
| Sonnet | 36/40 (90%) | 38/40 (95%) | 81/85 (95%) | 92/151 (61%) |
| Maintainer | 24/71 (34%) | 64/71 (90%) | 100/147 (68%) | 117/151 (77%) |

- The rows read one by one leave out every statement that a model shares with the maintainer, so they are the harder
  ones. The rule's rows were assumed right, so the columns that include them flatter everyone. The truth is probably in between.
- Sonnet's completeness is low mainly because of one report: it drafted nothing for Babel#580, which has 25 identifiers.
  Averaged by issue, it is 73%, and Opus's is 74%.
- The maintainer's low *usable* is no fault in those assertions. They came from investigating.

### Statements that only a model wrote

97 of the 288 statements were written by a model and not by the maintainer: Opus wrote 76 of them and Sonnet 55, 34 of
those in common. The maintainer has read 69 of the 97, on 26 issues, and **51 of those 69 follow from the original report**:

| Answer | Rows |
|---|---:|
| `yes` | 51 |
| `yes, from comment` | 4 |
| `yes for full text, but not the original report` | 1 |
| `opposite, might be right` | 1 |
| `no` | 8 |
| `unsure` | 4 |
| Not reviewed yet | 28 |

These are the rows of `review.csv` where `maintainer` is not `yes` and `opus` or `sonnet` is. 17 of the 28 not
reviewed yet are about Babel#1169. Not all of the 97 are new: 17 of the 51
are marked `implied` for the maintainer, because they must hold if what the maintainer did write holds.

## What is left to judge

Only the statements that a model wrote can change how usable or supported its drafts look. A `yes` on any row changes how
complete they are.

| Issue | Not reviewed yet | Of those, written by a model |
|---|---:|---:|
| [Babel#581](https://github.com/NCATSTranslator/Babel/issues/581) | 1 | 0 |
| [Babel#595](https://github.com/NCATSTranslator/Babel/issues/595) | 2 | 1 |
| [Babel#637](https://github.com/NCATSTranslator/Babel/issues/637) | 17 | 0 |
| [Babel#708](https://github.com/NCATSTranslator/Babel/issues/708) | 3 | 2 |
| [Babel#1165](https://github.com/NCATSTranslator/Babel/issues/1165) | 10 | 3 |
| [Babel#1169](https://github.com/NCATSTranslator/Babel/issues/1169) | 23 | 17 |
| [Babel#1215](https://github.com/NCATSTranslator/Babel/issues/1215) | 13 | 5 |
| **All** | **69** | **28** |

These are the rows of `review.csv` where `follows_from_report` is blank.

Two verdicts already given may be looked at again. Babel#547 and Babel#558 look like the same situation: both models asked for
the merge that the reporter wanted, and the maintainers decided to keep the two apart. They are answered differently:

| | The models' statement, that the two are one | The maintainer's, that they are not |
|---|---|---|
| Babel#547 | `opposite, might be right` | `yes, from comment` |
| Babel#558 | `no` | `yes` |

## What the maintainer noticed

- **Models fill gaps from their own knowledge.** Babel#101 names no identifiers, so both models supplied ChEBI roles. For
  "type 1 diabetes" (NameResolution#140) both supplied the right MONDO identifier, which the report does not give.
  On Babel#553 and Babel#559 Opus used PubChem and DrugBank identifiers that the maintainer could not find on the issue, though two of
  those four statements are "probably correct".
- **Some good tests belong to no report.** Three statements were `no` with the note that they would be good
  assertions anyway, and one of those is the maintainer's.
- **The review also checks the maintainer.** Two of the maintainer's assertions on Babel#101 had the wrong type (they
  should have been `biolink:ChemicalRole`), and are no longer on the issue. One on NameResolution#95 was an extrapolation.
- **Some questions have two defensible answers.** "Rats" could be the genus *Rattus* or the species *Rattus norvegicus*.
- **Much of the reading was repetition.** 13 of the 143 rows were noted as redundant with a broader one.

## What this does not show

- The rows are not a random sample. The Babel issues were read in order of number, as far as Babel#580, so the
  newest are missing, and 31 of the 143 are about Babel#101 alone.
- The figures still move as rows are read. When 84 rows had been read, Opus's supported share was 23 of 25, and now it is 38 of 47.
- One person judged each row once. They could see who wrote it, whether it passes and which identifiers the report
  lacks, any of which may have swayed the answer.
- Each model ran once. The reports are public, so either model may have seen the answers in training.
- Most of the maintainer's assertions were themselves drafted with a coding agent.

## What to change in the next run

1. **Ask two questions instead of one.** 49 of the 143 answers did not fit `yes`, `no` or `unsure`, because one column was
   asked two things. `follows_from_report` (yes, no, unsure) measures how well a model read the report. A second column, `use`, says what
   the assertion is good for: `issue` (it tests this problem, wherever it came from), `project` (worth having, but about
   something else), `no` or `unsure`. Babel#558 would then be `yes` for the first and `no` for the
   second. A third column isn't needed, because an assertion that is good for the issue is good for the project too.
2. **Show a statement once, under the broadest one that implies it.** If A, B and C are one thing, then so are A and C. 67 of
   the 288 rows say no more than another row about the same issue, so this leaves 221. A `yes` would carry down to the narrower
   statements, recorded as carried and not as read: in all 24 cases so far where the broader row was a `yes` and the
   narrower one was read, that was a `yes` too. Any other answer would not carry down, because a group can be wrong when one pair
   in it is right.
3. **Give the same statement with and without conflation one row**, saying who wrote which, with room to say if the
   answer differs. These do not imply each other in both directions, so step 2 does not catch them all. Both steps together leave 210 rows.
4. **Limit the rule to statements whose identifiers are all in the report.** Four of its 76 rows have one that is not
   (Babel#101, Babel#407, Babel#553 and NameResolution#127). On Babel#407, the same statement without conflation was then read
   and found not to follow from the original report.
5. **Try giving the models the comments too**, as a separate run, because 30 statements were supported only there. Leave
   out any made after the assertions were added, and any by the maintainer that give the answer.
