#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
# W4224: run the import-graph generator's --check for this distribution from a gate target. Arguments:
# the generator's executable, the distribution directory, its package. The test fails when the
# committed graph.json or dag.bzl differs by a byte from what the sources produce. (A copy of
# fence/graph_check.sh, W2995, itself a copy of hooks/graph_check.sh, W1503: one script for every
# distribution is a follow-up.)
set -eu
generator="$1"
dist="$2"
package="$3"
exec "$generator" --check --dist "$dist" --package "$package"
