---
name: training-feedback
description: Read the feedback learners leave on the MegaLinter training - the GitHub Discussions under each page of the course (giscus), the open issues of megalinter-training (lab error reports, questions, badge claims that failed the audit), and the MegaLinter discussions and issues that mention a lab - find what nobody answered yet, check each one against the labs and the product, draft the replies, and prepare a fix only when the course is wrong for everybody or the same step confused several learners. Use it when the user says "check the training feedback", "any new feedback on the course", "answer the learners", "process the training issues", or names an issue or discussion number of megalinter-training. Nothing is ever posted before the user has validated both the fixes and the replies.
allowed-tools: Bash Read Grep Glob Edit Write
metadata:
  internal: true
---

# Training feedback

Learners talk to the course in three places. This skill reads all of them, checks each remark against
the labs and the product, and drafts what to do. It posts nothing on its own.

## The one hard rule

**Nothing is posted, closed, labelled or committed before the user has validated both the fixes and the
replies.** Replying to a stranger on a public repository speaks for the project. Draft, show, wait.

Replies are written for the learner: plain, short, no jargon, thank them once, say what you checked, and
link the lab step. Never blame the learner, never promise a date, and never paste a log that holds a
token or a private repository name.

## 1. Find what waits for an answer

Work from the sibling clone `../megalinter-training` (see `training-impact`, "The sibling layout").

```bash
gh api graphql -f query='query { repository(owner:"oxsecurity", name:"megalinter-training") {
  discussions(first: 50, orderBy: {field: UPDATED_AT, direction: DESC}) { nodes {
    number title url category { name } comments(first: 1) { totalCount } updatedAt } } } }'
gh issue list -R oxsecurity/megalinter-training --state open --json number,title,labels,author,createdAt
gh search issues "megalinter-training" --owner oxsecurity --state open --json repository,number,title,url
```

Unanswered means: no comment from a maintainer, or the last comment is the learner's. Group them:

| Kind                     | Where                                          | Usual outcome                        |
|:-------------------------|:-----------------------------------------------|:-------------------------------------|
| A lab step fails         | Issue from the `lab-error` form, giscus thread | Reproduce, then fix the lab or reply |
| A question               | giscus thread, Discussions                     | Reply with the step, no fix          |
| A claim that failed      | Issue labelled `badge-claim` and `needs-work`  | Read the audit report, reply         |
| A MegaLinter product bug | MegaLinter issue mentioning a lab              | Route to `/fix-issue`, link the lab  |

## 2. Check every remark before believing it

A learner's remark is a hypothesis. Verify it three ways:

1. **Read the lab step** the learner names, in `labs/en/` (the reference), and the audit rule behind it
2. **Read the learner's fork, every time.** It is public. Compare it with the start state:

   ```bash
   gh repo view <login>/megalinter-training --json isFork,parent,defaultBranchRef,pushedAt
   gh api repos/<login>/megalinter-training/branches --jq '.[].name'
   gh run list -R <login>/megalinter-training --limit 5 --json name,conclusion,headBranch,event
   ```

   Look for the usual causes: Actions never enabled on the fork (the banner click), `init` not run, the
   course branch still the default, a secret missing, a free-tier limit reached (the Grafana Cloud free tier, the LLM
   key quota), an agent that did something different from the prompt
3. **Reproduce** the step on a throwaway fork when the cause is not visible. A fix based on a guess is
   worse than a reply that says "we are checking"

### Fix or reply only

- **Reply only** when the course is right and the learner hit their own environment (a missing tool, an
  expired token, a rate limit). Offer the exact step
- **Fix the course** when the lab is wrong for everybody, when the same step confused several learners,
  or when an agent can not follow the prompt as written. Open a course Pull Request with `training-update`,
  and say in the reply that the lab is being corrected
- **Fix MegaLinter** when the product is wrong. Route to `/fix-issue`, and add the finding to the
  "Found while training" list of the course Pull Request

## 3. Prepare the fixes

Use `training-update`, one course Pull Request at a time. Keep each fix small and name the labs it
re-verified. Anything that touches a seeded issue is checked by the course's `seeds-check.yml` on its Pull Request.

## 4. Draft the replies

Write one file for the batch, outside the repository (the scratchpad), one section per remark:

```markdown
## megalinter-training#<number>, Lab <N.M>

### Source
Link, learner login, what they reported, the step.

### Decision
Reply only, or fix (with the Pull Request), or product bug (with the issue).

### Reply
The text, ready to post.
```

### How to write a reply

- Start with what you found, not with an apology
- Quote the exact step or setting that matters, in the learner's own words when you can
- One next action, in a code block if it is a prompt to send to their agent
- If the cause was a limit of a free service, link its page
- Never close their issue: let them confirm, or let the stale rules do it

## 5. Post, only once the user says so

When the user validates the batch, post each reply with `gh issue comment` or the discussion mutation,
then link the posted comment in the batch file. Apply labels and close only what the user approved.
Report what was posted, what is still open, and which fixes are waiting for review.

## Related

- `training-update` makes the fixes, `training-impact` finds what a MegaLinter change breaks
- `training-publish` for the claim flow and its audit
- `e2e` (scenario `training`) reproduces a lab for real
