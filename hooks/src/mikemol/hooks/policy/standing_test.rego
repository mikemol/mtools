# Each rule: a witness that must deny, and a near-miss control that must not.
package mtools.hook_test

import rego.v1

import data.mtools.hook

bash(cmd) := {"tool_name": "Bash", "tool_input": {"command": cmd}}

edit(path) := {"tool_name": "Edit", "tool_input": {"file_path": path}}

denies(inp, n) if {
	some msg in hook.deny with input as inp
	startswith(msg, sprintf("standing %d:", [n]))
}

test_1_witness if denies(bash("git commit --no-verify -F /tmp/m"), 1)

test_1_control if not denies(bash("git commit -F /tmp/no-verify-notes"), 1)

test_3_witness if denies(bash("bazel test //... --nocache_test_results"), 3)

test_3_control if not denies(bash("bazel test //..."), 3)

test_7_witness if denies(edit("/home/mikemol/github/mtools/findings/CENSUS-paperkit-use.md"), 7)

test_7_control if not denies(edit("/home/mikemol/github/mtools/findings/CENSUS-other.md"), 7)

test_14_witness if denies(edit("/home/mikemol/github/mtools/hooks/warrants.bib"), 14)

test_14_write_witness if denies({"tool_name": "Write", "tool_input": {"file_path": "/home/mikemol/github/mtools/mdstruct/warrants.bib"}}, 14)

test_14_control if not denies(edit("/home/mikemol/github/mtools/hooks/rubric.tsv"), 14)

test_14_append_control if not denies(bash("mikemol-gen-warrants hooks cmdparse=X >> hooks/warrants.bib"), 14)

# the module form, which a venv without the console script uses (W501)
test_14_module_append_control if not denies(bash("hooks/.venv/bin/python3 -m mikemol.hooks.gen_warrants hooks cmdparse=X >> hooks/warrants.bib"), 14)

test_16_py_witness if denies(edit("/home/mikemol/github/mtools/.claude/design/probe.py"), 16)

test_16_write_rego_witness if denies({"tool_name": "Write", "tool_input": {"file_path": "/home/mikemol/github/mtools/.claude/x.rego"}}, 16)

test_16_relative_sh_witness if denies(edit(".claude/swarm3/run.sh"), 16)

# a worktree's own .claude/ is still .claude/
test_16_worktree_claude_witness if denies(edit("/r/.claude/worktrees/wf_1/.claude/tool.py"), 16)

test_16_worktree_control if not denies(edit("/home/mikemol/github/mtools/.claude/worktrees/wf_1/hooks/src/x.py"), 16)

test_16_notes_control if not denies(edit("/home/mikemol/github/mtools/.claude/design/notes.md"), 16)

test_16_outside_control if not denies(edit("/home/mikemol/github/mtools/hooks/src/claude.py"), 16)

test_16_lookalike_control if not denies(edit("/home/mikemol/github/mtools/not.claude/x.py"), 16)

# the user's ~/.claude/ is Claude Code's own (skills ship Python), not a repo's load-bearing code
test_16_home_claude_control if not denies(edit("/home/mikemol/.claude/skills/x/scripts/helper.py"), 16)

test_16_root_claude_control if not denies(edit("/root/.claude/skills/x/run.sh"), 16)

test_15_witness if denies(bash("git commit -m \"subject\""), 15)

test_15_bundled_witness if denies(bash("git -C /r commit -am \"subject\""), 15)

test_15_long_witness if denies(bash("git commit --message=subject"), 15)

test_15_control if not denies(bash("git -C /r commit -F /tmp/msg.txt"), 15)

test_15_amend_control if not denies(bash("git commit --amend -F /tmp/msg.txt"), 15)

test_15_quoted_control if not denies(note("git commit -m is refused"), 15)

test_15_other_subcommand_control if not denies(bash("git tag -m x v1"), 15)

test_12_witness if denies(bash("GIT_DIR=/home/mikemol/github/mtools/.git git log"), 12)

test_12_env_witness if denies(bash("env GIT_WORK_TREE=/home/mikemol/github/mtools git status"), 12)

test_12_quoted_value_witness if denies(bash("GIT_DIR=\"/home/mikemol/github/x/.git\" git log"), 12)

test_12_relative_witness if denies(bash("GIT_DIR=.git git log"), 12)

test_12_decoy_control if not denies(bash("GIT_DIR=/var/tmp/claude-1000/s/decoy/.git git log"), 12)

test_12_quoted_decoy_control if not denies(bash("GIT_INDEX_FILE='/tmp/decoy/index' git add x"), 12)

test_12_plain_git_control if not denies(bash("git -C /home/mikemol/github/mtools status"), 12)

test_12_quoted_note_control if not denies(note("live env GIT_DIR=/home/mikemol/github/mtools/.git refused"), 12)

test_12_substring_control if not denies(bash("MYGIT_DIR=/home/x true"), 12)

test_13_bare_witness if denies(bash("env -C hooks .venv/bin/python -m pytest -q tests"), 13)

test_13_no_faulthandler_witness if denies(bash("prlimit --cpu=120 --core=0 .venv/bin/python -m pytest -q"), 13)

test_13_no_timeout_witness if denies(bash(".venv/bin/pytest -q -o faulthandler_timeout=60"), 13)

# W4717: a wall timeout alone is no bound; the CPU limit is.
test_13_wall_timeout_alone_witness if denies(bash("timeout 120 .venv/bin/python -m pytest -q -o faulthandler_timeout=60"), 13)

test_13_cpu_without_core_witness if denies(bash("prlimit --cpu=120 .venv/bin/python -m pytest -q -o faulthandler_timeout=60"), 13)

test_13_core_without_cpu_witness if denies(bash("prlimit --core=0 .venv/bin/python -m pytest -q -o faulthandler_timeout=60"), 13)

test_13_cpu_in_another_segment_witness if denies(bash("prlimit --cpu=120 --core=0 true; .venv/bin/python -m pytest -q -o faulthandler_timeout=60"), 13)

test_13_fence_alone_witness if denies(bash("mikemol-fence --mem 2G .venv/bin/python -m pytest -q -o faulthandler_timeout=60"), 13)

test_13_wall_message_names_the_cpu_form if "standing 13: bound a pytest run by CPU time, not the clock: `prlimit --cpu=N --core=0 <python> -m pytest ... -o faulthandler_timeout=60` (`timeout N` only beside it)" in hook.deny with input as bash("timeout 120 .venv/bin/python -m pytest -q -o faulthandler_timeout=60")

test_13_control if not denies(bash("prlimit --cpu=120 --core=0 .venv/bin/python -m pytest -q -o faulthandler_timeout=60"), 13)

test_13_timeout_beside_cpu_control if not denies(bash("timeout 600 prlimit --cpu=120 --core=0 .venv/bin/python -m pytest -q -o faulthandler_timeout=60"), 13)

test_13_nice_and_env_control if not denies(bash("env -C hooks nice -n 19 prlimit --cpu=300 --core=0 .venv/bin/python -m pytest tests -o faulthandler_timeout=60"), 13)

test_13_absolute_prlimit_control if not denies(bash("/usr/bin/prlimit --cpu=60:90 --core=0 .venv/bin/pytest -q -o faulthandler_timeout=60"), 13)

test_13_bazel_control if not denies(bash("bazel test //hooks:pytest"), 13)

test_13_quoted_control if not denies(note("ran pytest -q, all green"), 13)

test_13_path_word_control if not denies(bash("cat hooks/tests/pytest.ini"), 13)

test_11_witness if denies(bash("python3 .claude/paths_forward_render.py"), 11)

test_11_control if not denies(bash("pathsforward/.venv/bin/mikemol-paths-forward --render"), 11)

# W236: a command that only QUOTES a token (a ledger note, a grep) is not the act the rule forbids.
note(text) := bash(sprintf("mikemol-paths-forward --ledger W1 done sweep \"%s\"", [text]))

test_1_quoted_control if not denies(note("never --no-verify here"), 1)

test_3_quoted_control if not denies(note("never --nocache_test_results by default"), 3)

test_11_quoted_control if not denies(note("paths_forward_render.py is retired"), 11)

test_11_grep_control if not denies(bash("grep -rn paths_forward_render.py .claude"), 11)

test_3_quote_naming_bazel_control if not denies(note("scoped to git/bazel then --nocache_test_results here"), 3)

test_1_quote_naming_git_control if not denies(note("git then --no-verify here"), 1)

test_3_flag_after_target if denies(bash("bazel test //hooks/... --nocache_test_results"), 3)

test_11_direct_exec if denies(bash(".claude/paths_forward_render.py --render"), 11)

# W238: rules that read input.facts, gathered by mikemol.hooks.standing_facts before opa runs.
in_repo(cmd, staged) := {
	"tool_name": "Bash",
	"tool_input": {"command": cmd},
	"cwd": "/r/sub",
	"facts": {"staged": staged},
}

test_9_witness if denies(in_repo("git checkout -- plant.py", ["/r/sub/plant.py"]), 9)

test_9_absolute_witness if denies(in_repo("git checkout -- /r/sub/plant.py", ["/r/sub/plant.py"]), 9)

test_9_dot_slash_witness if denies(in_repo("git checkout HEAD -- ./plant.py", ["/r/sub/plant.py"]), 9)

test_9_directory_witness if denies(in_repo("git checkout -- .", ["/r/sub/deep/plant.py"]), 9)

test_9_restore_witness if denies(in_repo("git restore plant.py", ["/r/sub/plant.py"]), 9)

test_9_unstaged_control if not denies(in_repo("git checkout -- other.py", ["/r/sub/plant.py"]), 9)

test_9_prefix_control if not denies(in_repo("git checkout -- plant", ["/r/sub/plant.py"]), 9)

test_9_branch_control if not denies(in_repo("git checkout main", ["/r/sub/main"]), 9)

test_9_restore_staged_control if not denies(in_repo("git restore --staged plant.py", ["/r/sub/plant.py"]), 9)

# W3350: the other spellings of git restore. A source flag names where the bytes come from and a
# worktree flag beside --staged reaches the working file again; a lone dot is the whole directory.
test_9_restore_source_witness if denies(in_repo("git restore --source=HEAD~1 plant.py", ["/r/sub/plant.py"]), 9)

test_9_restore_source_word_witness if denies(in_repo("git restore --source HEAD~1 plant.py", ["/r/sub/plant.py"]), 9)

test_9_restore_worktree_witness if denies(in_repo("git restore --staged --worktree plant.py", ["/r/sub/plant.py"]), 9)

test_9_restore_dot_witness if denies(in_repo("git restore .", ["/r/sub/plant.py"]), 9)

test_9_restore_other_file_control if not denies(in_repo("git restore other.py", ["/r/sub/plant.py"]), 9)

test_9_no_fact_control if not denies(bash("git checkout -- plant.py"), 9)

test_9_quoted_control if not denies(in_repo("mikemol-paths-forward --ledger W1 x y \"git checkout -- plant.py\"", ["/r/sub/plant.py"]), 9)

# W3350: the routes that discard or replace staged bytes without `git checkout --`.
test_9_checkout_dot_witness if denies(in_repo("git checkout .", ["/r/sub/deep/plant.py"]), 9)

test_9_checkout_ref_path_witness if denies(in_repo("git checkout HEAD plant.py", ["/r/sub/plant.py"]), 9)

test_9_stash_witness if denies(in_repo("git stash", ["/r/sub/plant.py"]), 9)

test_9_stash_push_witness if denies(in_repo("git stash push -m x", ["/r/sub/plant.py"]), 9)

test_9_reset_hard_witness if denies(in_repo("git reset --hard", ["/r/sub/plant.py"]), 9)

test_9_reset_hard_ref_witness if denies(in_repo("git reset --hard HEAD~1", ["/r/sub/plant.py"]), 9)

test_9_checkout_ref_unstaged_control if not denies(in_repo("git checkout HEAD other.py", ["/r/sub/plant.py"]), 9)

test_9_checkout_new_branch_control if not denies(in_repo("git checkout -b feature plant.py", ["/r/sub/plant.py"]), 9)

test_9_checkout_dot_unstaged_control if not denies(in_repo("git checkout .", []), 9)

test_9_stash_list_control if not denies(in_repo("git stash list", ["/r/sub/plant.py"]), 9)

test_9_stash_pop_control if not denies(in_repo("git stash pop", ["/r/sub/plant.py"]), 9)

test_9_stash_no_plant_control if not denies(in_repo("git stash", []), 9)

test_9_stash_no_fact_control if not denies(bash("git stash"), 9)

test_9_reset_soft_control if not denies(in_repo("git reset --soft HEAD~1", ["/r/sub/plant.py"]), 9)

test_9_reset_mixed_control if not denies(in_repo("git reset plant.py", ["/r/sub/plant.py"]), 9)

test_9_stash_quoted_control if not denies(in_repo("mikemol-paths-forward --ledger W1 x y \"git stash\"", ["/r/sub/plant.py"]), 9)

test_9_clean_residue_control if not denies(in_repo("git clean -fd", ["/r/sub/plant.py"]), 9)

queue_path := "/p/.claude/paths-forward.json"

pf(args) := {
	"tool_name": "Bash",
	"tool_input": {"command": sprintf("mikemol-paths-forward --state %s %s", [queue_path, args])},
	"cwd": "/p",
	"facts": {"queue": {"path": queue_path, "held": ["W7"]}},
}

test_5_status_witness if denies(pf("--update W7 --status ready"), 5)

test_5_status_equals_witness if denies(pf("--update W7 --status=working"), 5)

test_5_kind_witness if denies(pf("--update W7 --blocked-kind agent"), 5)

test_5_empty_blocked_on_witness if denies(pf("--update W7 --blocked-on \"\""), 5)

test_5_bare_blocked_on_witness if denies(pf("--update W7 --blocked-on --next x"), 5)

test_5_drop_witness if denies(pf("--drop W7 superseded"), 5)

test_5_relative_state_witness if denies(
	{
		"tool_name": "Bash",
		"tool_input": {"command": "mikemol-paths-forward --state .claude/paths-forward.json --update W7 --status ready"},
		"cwd": "/p",
		"facts": {"queue": {"path": queue_path, "held": ["W7"]}},
	},
	5,
)

test_5_unheld_control if not denies(pf("--update W8 --status ready"), 5)

test_5_evidence_control if not denies(pf("--update W7 --evidence-append \"asked again\""), 5)

test_5_keeps_hold_control if not denies(pf("--update W7 --blocked-on operator --next x"), 5)

test_5_symbol_prefix_control if not denies(pf("--update W70 --status ready"), 5)

# W3362: the writer is known by its argument shape, so no spelling of its name hides a lift.
held_call(cmd) := {
	"tool_name": "Bash",
	"tool_input": {"command": cmd},
	"cwd": "/p",
	"facts": {"queue": {"path": queue_path, "held": ["W7"]}},
}

state_args := "--state /p/.claude/paths-forward.json"

test_5_variable_witness if denies(held_call(sprintf("PF=/x/bin/mikemol-paths-forward; $PF %s --update W7 --status done", [state_args])), 5)

test_5_bare_variable_witness if denies(held_call(sprintf("$PF %s --update W7 --status ready", [state_args])), 5)

test_5_braced_variable_witness if denies(held_call(sprintf("${PF} %s --update W7 --status ready", [state_args])), 5)

test_5_substitution_witness if denies(held_call(sprintf("$(command -v mikemol-paths-forward) %s --update W7 --status ready", [state_args])), 5)

test_5_copied_binary_witness if denies(held_call(sprintf("/tmp/pfcopy %s --update W7 --status ready", [state_args])), 5)

test_5_function_witness if denies(held_call(sprintf("pf() { mikemol-paths-forward \"$@\"; }; pf %s --drop W7 superseded", [state_args])), 5)

test_5_wrapper_witness if denies(held_call(sprintf("env -C /p nice -n 19 /opt/w %s --update W7 --blocked-kind agent", [state_args])), 5)

test_5_unreadable_state_witness if denies(held_call("$PF --state \"$Q\" --update W7 --status ready"), 5)

test_5_variable_state_witness if denies(held_call("$PF --state $Q --update W7 --status ready"), 5)

test_5_substitution_state_witness if denies(held_call("$PF --state $(pwd)/q.json --update W7 --status ready"), 5)

test_5_unreadable_symbol_witness if denies(held_call(sprintf("$PF %s --update $SYM --status done", [state_args])), 5)

test_5_quoted_symbol_witness if denies(held_call(sprintf("$PF %s --update \"W7\" --status done", [state_args])), 5)

test_5_unreadable_names_could_not_judge if {
	some msg in hook.deny with input as held_call("$PF --state \"$Q\" --update W7 --status ready")
	contains(msg, "could not judge")
}

test_5_variable_unheld_control if not denies(held_call(sprintf("$PF %s --update W8 --status ready", [state_args])), 5)

test_5_variable_other_queue_control if not denies(held_call("$PF --state /q/other.json --update W7 --status ready"), 5)

test_5_variable_evidence_control if not denies(held_call(sprintf("$PF %s --update W7 --evidence-append \"asked\"", [state_args])), 5)

test_5_variable_keeps_hold_control if not denies(held_call(sprintf("$PF %s --update W7 --blocked-on operator --next x", [state_args])), 5)

test_5_unreadable_no_lift_control if not denies(held_call("$PF --state \"$Q\" --update W7 --evidence-append x"), 5)

test_5_unreadable_no_held_control if not denies(
	{
		"tool_name": "Bash",
		"tool_input": {"command": "$PF --state \"$Q\" --update W7 --status ready"},
		"cwd": "/p",
		"facts": {"queue": {"path": queue_path, "held": []}},
	},
	5,
)

test_5_unreadable_no_fact_control if not denies(bash("$PF --state \"$Q\" --update W7 --status ready"), 5)

test_5_quoted_mention_control if not denies(held_call("echo \"--state S --update W7 --status ready\""), 5)

test_5_no_state_flag_control if not denies(held_call("tool --update W7 --status ready"), 5)

test_5_other_queue_control if not denies(
	{
		"tool_name": "Bash",
		"tool_input": {"command": "mikemol-paths-forward --state /q/other.json --update W7 --status ready"},
		"cwd": "/p",
		"facts": {"queue": {"path": queue_path, "held": ["W7"]}},
	},
	5,
)

# W3350: the queue JSON itself, through each edit tool, with or without a gathered fact.
test_5_file_edit_witness if denies(edit(queue_path), 5)

test_5_file_write_witness if denies({"tool_name": "Write", "tool_input": {"file_path": queue_path}}, 5)

test_5_file_notebook_witness if denies({"tool_name": "NotebookEdit", "tool_input": {"file_path": queue_path}}, 5)

test_5_file_other_repo_witness if denies(edit("/home/mikemol/github/other/.claude/paths-forward.json"), 5)

test_5_file_relative_witness if denies(edit(".claude/paths-forward.json"), 5)

test_5_file_ledger_control if not denies(edit("/p/.claude/paths-forward.ledger"), 5)

test_5_file_lookalike_control if not denies(edit("/p/.claude/paths-forward.json.bak"), 5)

test_5_file_other_json_control if not denies(edit("/p/.claude/settings.json"), 5)

test_5_file_not_a_queue_control if not denies(edit("/p/docs/paths-forward.json"), 5)

# W3350: MultiEdit is outside no rule that Edit is inside.
multi(path) := {"tool_name": "MultiEdit", "tool_input": {"file_path": path}}

test_multiedit_queue_witness if denies(multi(queue_path), 5)

test_multiedit_rule_7_witness if denies(multi("/home/mikemol/github/mtools/findings/CENSUS-paperkit-use.md"), 7)

test_multiedit_rule_14_witness if denies(multi("/home/mikemol/github/mtools/hooks/warrants.bib"), 14)

test_multiedit_rule_16_witness if denies(multi("/home/mikemol/github/mtools/.claude/design/probe.py"), 16)

test_multiedit_rule_4_witness if denies(multi("/home/mikemol/github/mtools/hooks/ratchet-preview.txt"), 4)

test_multiedit_control if not denies(multi("/home/mikemol/github/mtools/hooks/rubric.tsv"), 14)

test_5_no_fact_control if not denies(bash(sprintf("mikemol-paths-forward --state %s --update W7 --status ready", [queue_path])), 5)

baseline_edit(old, new) := {"tool_name": "Edit", "tool_input": {
	"file_path": "/r/hooks/ratchet-preview.txt",
	"old_string": old,
	"new_string": new,
}}

test_4_grow_witness if denies(baseline_edit("a:1\n", "a:1\nb:2\n"), 4)

test_4_from_empty_witness if denies(baseline_edit("", "b:2\n"), 4)

test_4_shrink_control if not denies(baseline_edit("a:1\nb:2\n", "a:1\n"), 4)

test_4_same_count_control if not denies(baseline_edit("a:1\n", "a:2\n"), 4)

test_4_blank_line_control if not denies(baseline_edit("a:1\n", "a:1\n\n"), 4)

test_4_other_file_control if not denies(
	{"tool_name": "Edit", "tool_input": {
		"file_path": "/r/hooks/rubric.tsv",
		"old_string": "",
		"new_string": "b:2\n",
	}},
	4,
)

baseline_write(content, facts) := {
	"tool_name": "Write",
	"tool_input": {"file_path": "/r/hooks/ratchet-preview.txt", "content": content},
	"facts": facts,
}

test_4_write_witness if denies(baseline_write("a:1\nb:2\n", {"target_lines": 1}), 4)

# a Write over a baseline whose current size could not be read is refused (fail closed)
test_4_write_unread_witness if denies(baseline_write("a:1\n", {}), 4)

test_4_write_lower_control if not denies(baseline_write("a:1\n", {"target_lines": 2}), 4)

test_4_write_same_control if not denies(baseline_write("a:1\nb:2\n", {"target_lines": 2}), 4)

door_facts(rises) := {"target_lines": 1, "target_rel": "hooks/ratchet-preview.txt", "rebaselines": rises}

door_edit(rises) := object.union(baseline_edit("a:1\n", "a:1\nb:2\n"), {"facts": door_facts(rises)})

declared := {"ratchet": "hooks/ratchet-preview.txt", "old": 1, "new": 2}

# the door (W1977 option 2): a rise an entry names by current and resulting size is admitted
test_4_door_edit_witness if not denies(door_edit([declared]), 4)

test_4_door_write_witness if not denies(baseline_write("a:1\nb:2\n", door_facts([declared])), 4)

# each wrong field closes it again
test_4_door_wrong_old_control if denies(door_edit([object.union(declared, {"old": 2})]), 4)

test_4_door_wrong_new_control if denies(door_edit([object.union(declared, {"new": 3})]), 4)

test_4_door_wrong_file_control if denies(door_edit([object.union(declared, {"ratchet": "mdstruct/ratchet-preview.txt"})]), 4)

test_4_door_no_entries_control if denies(door_edit([]), 4)

test_4_door_write_wrong_new_control if denies(baseline_write("a:1\nb:2\nc:3\n", door_facts([declared])), 4)

test_read_is_never_denied if {
	count(hook.deny) == 0 with input as {"tool_name": "Read", "tool_input": {"file_path": "findings/CENSUS-paperkit-use.md"}}
}

# W511 rule 6: an embargoed path (queue field `embargoes`, read into facts.embargoes) is not
# edited while the record stands; the rule lifts with the record.
embargo_fact := [{
	"path": "/r/findings/CENSUS-deps-build-ANALYSIS.md",
	"rel": "findings/CENSUS-deps-build-ANALYSIS.md",
	"reason": "paperkit-use freeze held",
}]

embargoed_edit(tool, path, cwd) := {
	"tool_name": tool,
	"tool_input": {"file_path": path},
	"cwd": cwd,
	"facts": {"embargoes": embargo_fact},
}

test_6_edit_witness if denies(embargoed_edit("Edit", "/r/findings/CENSUS-deps-build-ANALYSIS.md", "/r"), 6)

test_6_write_witness if denies(embargoed_edit("Write", "/r/findings/CENSUS-deps-build-ANALYSIS.md", "/r"), 6)

test_6_relative_witness if denies(embargoed_edit("Edit", "findings/CENSUS-deps-build-ANALYSIS.md", "/r"), 6)

# a swarm worktree's copy lands in the project on integration
test_6_worktree_witness if denies(embargoed_edit("Edit", "/r/.claude/worktrees/wf_1/findings/CENSUS-deps-build-ANALYSIS.md", "/r/.claude/worktrees/wf_1"), 6)

test_6_reason_is_shown if {
	some msg in hook.deny with input as embargoed_edit("Edit", "/r/findings/CENSUS-deps-build-ANALYSIS.md", "/r")
	contains(msg, "paperkit-use freeze held")
}

test_6_other_file_control if not denies(embargoed_edit("Edit", "/r/findings/CENSUS-other.md", "/r"), 6)

test_6_other_project_control if not denies(embargoed_edit("Edit", "/elsewhere/findings/CENSUS-deps-build-ANALYSIS.md", "/elsewhere"), 6)

# the record lifted: the queue was read and holds no embargo
test_6_lifted_control if not denies(
	{
		"tool_name": "Edit",
		"tool_input": {"file_path": "/r/findings/CENSUS-deps-build-ANALYSIS.md"},
		"cwd": "/r",
		"facts": {"embargoes": []},
	},
	6,
)

test_6_no_fact_control if not denies(edit("/r/findings/CENSUS-deps-build-ANALYSIS.md"), 6)

test_6_read_control if not denies(
	{
		"tool_name": "Read",
		"tool_input": {"file_path": "/r/findings/CENSUS-deps-build-ANALYSIS.md"},
		"cwd": "/r",
		"facts": {"embargoes": embargo_fact},
	},
	6,
)
