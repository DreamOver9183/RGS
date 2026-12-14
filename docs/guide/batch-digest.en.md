[繁體中文](batch-digest.md) | **English** · [Back to README](../../README.en.md)

# Delegation: batch and digest

These subcommands do not change code. They hand large, noisy work where you only need the conclusion to Gemini. agy runs read-only in an empty temp folder and cannot reach your project.

**digest: long documents or logs**

```
/rgs-main digest logs/app.log which errors happened before the crash, and why?
```

- Lines are first filtered by keyword (for example `ERROR|WARN`), then split into chunks that are processed in parallel.
- Every conclusion comes with a file, line numbers and a verbatim quote. The script checks each quote against the original file and marks it ✓ (verified) or ✗ (check by hand).
- This exists because Gemini, given a very long input at once, once missed an error while claiming it had found them all.

**batch: bulk data**

```
/rgs-main batch transliterate the English names in data/names.jsonl into Traditional Chinese
```

- The input is JSONL, one record per line, each with a unique `id`. You can send only the fields that are needed and attach a validator for automatic checks.
- By default it runs 8 agy processes in parallel, 40 records per batch.
- Every reply is saved. After an interruption or a quota stop, rerunning the same command sends only what is missing.
- Claude suggests a small trial run first and spot-checks the results before you use them.
