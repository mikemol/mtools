<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright (c) 2026 Mike Mol -->

# mikemol-marks

Typed host marks: reviews, rulings and slot words as records committed to a ref per repo, written and read through one schema.

## Writing a mark

    mikemol-marks write --state <queue file>   < record.json

The record is JSON on standard input. It names the repository it is addressed to (`repo`); the
command reads the git top of the queue file's own directory and writes into that repository's
`refs/host/marks`; the repositories sit beside the one that holds the queue. Exit 0 prints
`Written <ref> <commit>`. Exit 1 prints `NotWritten: <why>` on standard error, for a record that
does not parse as well as for a git step that failed. Exit 2 is a usage error and nothing is
written.
