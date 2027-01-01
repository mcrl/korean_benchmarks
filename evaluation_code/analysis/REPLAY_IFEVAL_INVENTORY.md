# Offline Ko-IFEval inventory replay

This opt-in tool verifies the nine verifier-family counts in Table 8 of [KBS (AACL 2026)](https://aclanthology.org/2026.aacl-long.198/) against the pinned public code. It checks linked classes and the explicit ID/argument counts in the checked-in sample workbook. It does not validate each verifier, run models, or reproduce published scores.

Tested with Python 3.12 and openpyxl 3.1.5. From the repository root containing this example:

```sh
git worktree add --detach ../kbs-replay-base 95832114f759ff524a8bdc50b15cf1a3d2f0e295
python evaluation_code/analysis/replay_ifeval_inventory.py --source ../kbs-replay-base --output /tmp/kbs-ifeval-replay.json
```

The explicit source pin ensures comparability with the published inventory. The script uses only checked-in source/sample files and factual counts from the paper; no full dataset downloads, API keys, models or additional data are needed. The sample workbook is already part of the upstream source and is not copied into this example.

Expected: 30 distinct IDs; nine matching family counts; two sample records with four instruction references and aligned argument counts. Two controlled local registry changes must be rejected, and registry/sample order invariance must hold. The process returns nonzero on failed integrity checks. The reported 9,396 items are a documentary reconciliation of the paper and README, not a count of accessed full-corpus rows.

AI assistance was used for the audit, validation, and draft.
