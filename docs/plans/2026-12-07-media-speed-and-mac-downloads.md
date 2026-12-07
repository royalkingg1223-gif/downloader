# GPT Sol prompt for media speed and Mac downloads

Work in the Media Converter repository. Fix avoidable waits when someone downloads or converts media, and make the macOS installer as easy to find as the Windows installer.

1. Read `AGENTS.md` and the relevant repo skills. Trace a job from submission through acquisition, inspection, conversion and validation. Use a reproducible sample and time the stages so you can identify the work responsible for the wait.
2. Write a regression test for the bottleneck, reproduce it on the current code, then make the smallest fix that removes that work. Preserve the selected quality, cancellation, editor-compatible output and validation before download. Keep the user's original file safe.
3. Inspect the published GitHub release for Apple Silicon and Intel DMGs. Verify each asset and give each Mac model a clearly labelled download next to Windows, with brief instructions for choosing the right one and installing it. Report any missing asset or unsigned build accurately.
4. Run the regression tests, the full pytest suite and a real conversion. Report the sample, before and after timings, validation results, verified download links and any platform checks that still need a Mac. Distinguish changes in the checkout from fixes users can already download.
5. When the owner requests publication, use the repo’s release workflow to build the patch for all three targets. Verify the tag, native smoke tests, release assets and checksums before sharing the public links.

Keep this change within the current architecture. A network transfer and a required re-encode can both take time, so tie any speed claim to the workload you measured.
