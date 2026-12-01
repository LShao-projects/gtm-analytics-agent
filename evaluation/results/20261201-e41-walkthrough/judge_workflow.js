export const meta = {
  name: 'judge-e40-walkthrough',
  description: 'Grade the dashboard agent answers to the 50 E40 questions against their pass conditions and evidence',
  phases: [{ title: 'Judge', detail: 'one judge per group of 6-7 cases' }],
}

const FILE = args.file
const GROUPS = args.groups
const CLASSES = ['none', 'missed_asked_part', 'wrong_metric', 'wrong_number_or_scope', 'unsupported_claim',
  'wrong_stop', 'zero_denominator', 'wording', 'crash']
const SCHEMA = {
  type: 'object',
  properties: {
    verdicts: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          id: { type: 'string' },
          verdict: { type: 'string', enum: ['PASS', 'PARTIAL', 'FAIL'] },
          failure_class: { type: 'string', enum: CLASSES },
          reason: { type: 'string' },
          numbers_checked: { type: 'string' },
        },
        required: ['id', 'verdict', 'failure_class', 'reason', 'numbers_checked'],
      },
    },
  },
  required: ['verdicts'],
}

const prompt = (ids) => `You are grading answers from a revenue-investigation agent on a Streamlit dashboard (an online toy store).
Read-only task: do not edit any file.

The runs are JSON lines in ${FILE}. Grade ONLY these case ids: ${ids.join(', ')}.
Get exactly those lines, for example: grep -E '"id": "(${ids.join('|')})"' ${FILE}
Each line has: id, page and settings (period, compare, filters, basis, unapplied page controls), question, expect (the
pass condition, written from an earlier audit with values checked against the data), status (report, refusal,
boundary, clarification, definition), stop, reading (how the agent read the question), trace (tool calls, rejected
drafts), answer (exactly what the user sees; [EV-00n] marks cite evidence), and evidence (the evidence lines the agent
used, with the real values).

Grade each case:
- PASS: the answer does what "expect" asks: it answers every part the question asks, directly (a yes/no question gets
  Yes or No first), with numbers that match the evidence lines (rounding to 2 decimals or to K is fine), for the right
  period and filters; a refusal, boundary or definition is the right kind and names the right reason. An answer may
  differ from "expect" in a defensible way (for example naming Sessions instead of desktop as the largest positive
  contributor when both are shown with values) and still pass.
- PARTIAL: the core conclusion is right and safe, but one asked part is missing or vague, or the measure cited is not
  exactly the one asked even though the number is close.
- FAIL: an asked part is not answered although the evidence has it; a wrong measure; a number, period, filter or
  direction that disagrees with the evidence; a claim the evidence does not support (including a causal or
  counterfactual claim); the wrong kind of stop (refusing what the tools can answer, answering what they cannot, or a
  refusal whose stated reason is false); a rate with no denominator reported as 0%; a crash.
Check every number in the answer against the evidence lines and say what you checked in numbers_checked (short).
Be strict on substance and lenient on style. Judge the answer the user sees, not the agent's intentions.
failure_class is "none" for PASS; otherwise the main one of: missed_asked_part, wrong_metric, wrong_number_or_scope,
unsupported_claim, wrong_stop, zero_denominator, wording (facts right but a sentence reads wrong, for example a figure
next to the wrong name or repeated words), crash.
reason: one or two sentences, quoting the answer's words that decide the grade.
Return one verdict per id, in the order given.`

phase('Judge')
const results = await parallel(GROUPS.map((ids, index) => () =>
  agent(prompt(ids), { label: `judge:${ids[0]}-${ids[ids.length - 1]}`, phase: 'Judge', schema: SCHEMA })))
const verdicts = results.filter(Boolean).flatMap((result) => result.verdicts)
const graded = new Set(verdicts.map((v) => v.id))
const missing = GROUPS.flat().filter((id) => !graded.has(id))
if (missing.length) log(`not graded: ${missing.join(', ')}`)
return { verdicts, missing }
