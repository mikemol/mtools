# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The plan-admission config reproduces luthen's constants and fails closed for others (W1844).

⚑ THE DEFAULT IS THE SAFE ONE: a config that names no switches has privilege drop and root custody
on, so a consumer that forgets them is protected, and only an explicit config turns either off.
"""

from pathlib import Path

from mikemol.expect import That, holds

from mikemol.waldo import planconfig
from mikemol.waldo.planconfig import PlanConfig

_ROOT = Path("/r")


def _bare() -> PlanConfig:
    return PlanConfig(
        root=_ROOT,
        terraform=_ROOT / "tf",
        policy=_ROOT / "pol",
        rego_package="estate",
        opa_pin="1.20.2",
        user_state=_ROOT / "st",
    )


def test_the_luthen_config_is_todays_constants_over_the_repo_root() -> None:
    """Terraform, policy, state, package, pin, host roots and prefix are opa_plan's constants."""
    cfg = planconfig.luthen(_ROOT)
    That(cfg.terraform).equals(_ROOT / "terraform")
    That(cfg.policy).equals(_ROOT / "policy")
    That(cfg.user_state).equals(_ROOT / ".claude" / "opa_plan")
    That(cfg.root_state).equals(Path("/var/lib/luthen/opa_plan"))
    That((cfg.rego_package, cfg.opa_pin, cfg.temp_prefix)).equals(("luthen", "1.20.2", "luthen."))
    That(cfg.root_planned).equals(frozenset({"host"}))


def test_the_queries_are_luthens_for_luthen_and_the_consumers_for_a_consumer() -> None:
    """data.luthen.plan and data.luthen.interlocks.<kind>.defer, with the package swapped."""
    cfg = planconfig.luthen(_ROOT)
    That(cfg.plan_query()).equals("data.luthen.plan")
    That(cfg.interlock_query("tier_compact")).equals("data.luthen.interlocks.tier_compact.defer")
    That(_bare().plan_query()).equals("data.estate.plan")
    That(cfg.interlocks()).equals(_ROOT / "policy" / "interlocks")


def test_the_witness_and_precondition_declarations_live_under_the_policy() -> None:
    """Central, so the policy digest hashes them into every verdict."""
    cfg = planconfig.luthen(_ROOT)
    That(cfg.witness_data()).equals(_ROOT / "policy" / "witnesses" / "data.json")
    That(cfg.preconditions_data()).equals(_ROOT / "policy" / "preconditions" / "data.json")


def test_a_host_root_keeps_its_records_in_the_root_owned_directory() -> None:
    """The root-planned root uses the root state, any other root the user's."""
    cfg = planconfig.luthen(_ROOT)
    That(cfg.state_dir("host")).equals(Path("/var/lib/luthen/opa_plan"))
    That(cfg.state_dir("stage2")).equals(_ROOT / ".claude" / "opa_plan")


def test_a_config_that_names_no_switches_has_both_security_rules_on() -> None:
    """Fail closed: privilege drop and root custody default ON."""
    cfg = _bare()
    holds(cfg.drop_privileges is True)
    holds(cfg.root_custody is True)


def test_custody_off_sends_every_root_to_the_users_state() -> None:
    """A consumer without root turns custody off and has no root-owned directory to use."""
    cfg = planconfig.luthen(_ROOT)
    open_cfg = PlanConfig(
        root=cfg.root,
        terraform=cfg.terraform,
        policy=cfg.policy,
        rego_package=cfg.rego_package,
        opa_pin=cfg.opa_pin,
        user_state=cfg.user_state,
        root_state=cfg.root_state,
        root_planned=cfg.root_planned,
        root_custody=False,
    )
    That(open_cfg.state_dir("host")).equals(cfg.user_state)
