# Action Summary Template: AI Patch Investigation

Render the GitHub Actions summary using the sections below in order. All sections are mandatory; skip content using "None" only when no items exist.

1. **Headline**
   - Format: `AI Patch Recovery: <Session Status>` where status ∈ {Success, Manual Follow-up Needed, Skipped (No API Key)}.
2. **Run Context**
   - Include Composer command, failure signature hash, retries used, session UUID.
3. **Automated Actions**
   - Bullet list derived from investigation log entries with outcome `success` or `warning`.
4. **Evidence Links**
   - Table with columns `Source` and `Purpose`, mirroring canonical URLs recorded in the log.
5. **File Adjustments**
   - Table with columns `Path`, `Change`, `Reason`. If no adjustments, list "None".
6. **Follow-up Guidance**
   - Bullet list from `manual_follow_up` array when the session ends in `manual-needed`.
7. **Log Reference**
   - Provide location to download or inspect the JSONL log.

All generated Markdown MUST be idempotent so re-running Sentinel appends a new summary section rather than overwriting previous runs.
