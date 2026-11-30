"""Step 1: Plan Hearing (`challenge` with dual advocates and `judge` with Case Law)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Callable

from courtroom.agents import build_prompt, default_mock_factory
from courtroom.docket import create_docket_from_plan
from courtroom.evidence import verify_exhibit
from courtroom.law import assemble_law, record_court_precedent, route_law
from courtroom.markdown_compiler import compile_plan_file, compile_rebuttal_file
from courtroom.opus_client import (
    CourtClient,
    HostDelegationRequired,
    blind_payload,
    resolve_provider_and_model,
)
from courtroom.schemas import validate_schema


class RebuttalValidationError(ValueError):
    """Raised when a rebuttal misses objections or cites non-existent evidence."""


def _infer_repo_root(
    plan_path: Path,
    law_dir: str | Path | None = None,
    repo_root: str | Path | None = None,
) -> Path:
    if repo_root is not None:
        return Path(repo_root)
    if plan_path.parent.name == "plans":
        return plan_path.parent.parent
    if law_dir is not None and Path(law_dir).name == "law":
        return Path(law_dir).parent
    return plan_path.parent


def _collect_plan_files(plan: dict[str, Any]) -> list[str]:
    files: list[str] = []
    br = plan.get("blast_radius") or {}
    files.extend(str(f) for f in br.get("allowed_files", []) if f)
    for ev in plan.get("evidence", []):
        src = str(ev.get("source", "") or "")
        if src and not src.startswith("http") and src != "shell":
            files.append(src)
    return list(dict.fromkeys(files))


def _load_plan_law(plan: dict[str, Any], law_dir: str | Path, full_law: bool = False) -> str:
    if full_law:
        return assemble_law(law_dir)
    routed = route_law(
        law_dir,
        changed_files=_collect_plan_files(plan),
        query=str(plan.get("goal", "")),
        active_only=True,
        include_disabled=False,
    )
    return routed["law_text"]


def _verify_plan_evidence(
    plan: dict[str, Any],
    repo_root: Path | None = None,
    source_lookup: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    results = []
    for ev in plan.get("evidence", []):
        res = verify_exhibit(
            ev,
            repo_root=repo_root,
            source_lookup=source_lookup,
            require_receipt=True,
        )
        results.append(res)
    return results


def _find_unverified_item_citations(
    plan: dict[str, Any],
    rebuttal: dict[str, Any] | None,
    evidence_audit: list[dict[str, Any]],
) -> dict[str, list[str]]:
    audit_by_id = {
        str(ev["id"]): ev for ev in evidence_audit if isinstance(ev, dict) and ev.get("id")
    }
    defend_ids: dict[str, list[str]] = {}
    if rebuttal:
        for resp in rebuttal.get("responses", []):
            if resp.get("stance") == "defend":
                defend_ids.setdefault(str(resp["item_id"]), []).extend(
                    str(eid) for eid in resp.get("evidence_ids", [])
                )

    bad_by_item: dict[str, list[str]] = {}
    for item in plan.get("items", []):
        iid = str(item["id"])
        cited = list(dict.fromkeys([*(str(e) for e in item.get("evidence_ids", [])), *defend_ids.get(iid, [])]))
        bad = [
            f"{eid} ({audit_by_id.get(eid, {}).get('reason', 'UNVERIFIED')})"
            for eid in cited
            if audit_by_id.get(eid, {}).get("status") != "VERIFIED"
        ]
        if bad:
            bad_by_item[iid] = bad
    return bad_by_item


def _enforce_bailiff_gate(
    plan: dict[str, Any],
    rebuttal: dict[str, Any] | None,
    evidence_audit: list[dict[str, Any]],
    verdict: dict[str, Any],
) -> dict[str, Any]:
    """Deterministically reject any plan/item relying on UNVERIFIED Bailiff citations."""
    bad_by_item = _find_unverified_item_citations(plan, rebuttal, evidence_audit)
    if not bad_by_item:
        return verdict

    rulings_by_id = {
        str(r["item_id"]): dict(r) for r in verdict.get("item_rulings", []) if isinstance(r, dict)
    }
    for item in plan.get("items", []):
        iid = str(item["id"])
        if iid in bad_by_item:
            msg = f"Bailiff hard-gate rejected {iid}: UNVERIFIED evidence {bad_by_item[iid]}"
            existing = rulings_by_id.get(iid, {"item_id": iid, "conditions": []})
            existing["verdict"] = "reject"
            existing["conditions"] = list(
                dict.fromkeys([*existing.get("conditions", []), "Replace UNVERIFIED citations with Bailiff-VERIFIED exhibits."])
            )
            existing["rationale"] = msg
            rulings_by_id[iid] = existing

    conditions = list(verdict.get("binding_conditions", []))
    conditions.append("Plan rejected by deterministic Bailiff gate due to UNVERIFIED citations.")
    verdict_out = dict(verdict)
    verdict_out["overall"] = "rejected"
    verdict_out["item_rulings"] = list(rulings_by_id.values())
    verdict_out["binding_conditions"] = list(dict.fromkeys(conditions))
    verdict_out["new_precedents"] = []
    return validate_schema(verdict_out, "verdict")


def challenge(
    plan_path: str | Path,
    law_dir: str | Path,
    client: CourtClient,
    out_path: str | Path | None = None,
    repo_root: str | Path | None = None,
    source_lookup: dict[str, str] | None = None,
    response_factory: Callable[..., Any] | None = None,
    full_law: bool = False,
) -> dict[str, Any]:
    """Run Prosecutor (Risk) and Public Defender (YAGNI) against a plan."""
    p_path = Path(plan_path)
    plan = compile_plan_file(p_path)
    mode = plan.get("mode", "pipeline")
    law_text = _load_plan_law(plan, law_dir, full_law=full_law)
    root = _infer_repo_root(p_path, law_dir=law_dir, repo_root=repo_root)
    evidence_audit = _verify_plan_evidence(plan, repo_root=root, source_lookup=source_lookup)

    factory = response_factory or (default_mock_factory if client.provider == "mock" else None)

    stem = p_path.stem.split(".")[0]
    target = Path(out_path) if out_path is not None else p_path.with_name(f"{stem}.challenge.json")
    target.parent.mkdir(parents=True, exist_ok=True)

    if client.provider == "host" and factory is None and client.sampling_fn is None:
        prompts: list[dict[str, Any]] = []
        for role in ("prosecutor", "public_defender"):
            sys_prompt, usr_prompt, schema_name = build_prompt(
                role,
                mode=mode,
                law=law_text,
                plan=plan,
                bailiff_evidence_audit=evidence_audit,
            )
            prompts.append(
                {
                    "role": role,
                    "schema_name": schema_name,
                    "system_prompt": sys_prompt,
                    "user_prompt": blind_payload(usr_prompt),
                }
            )
        req_target = target.with_name(f"{stem}.host_challenge_request.json")
        req_payload = {
            "plan_id": plan["plan_id"],
            "status": "awaiting_host_review",
            "request_path": str(req_target),
            "target_challenge_path": str(target),
            "bailiff_evidence_audit": evidence_audit,
            "prompts": prompts,
            "objections": [],
            "instructions": (
                "Run each prompt in an isolated subagent (no conversation history), merge their "
                "objections into a 'challenge' JSON object, and submit via `courtroom plan record-challenge`."
            ),
        }
        req_target.write_text(json.dumps(req_payload, indent=2) + "\n", encoding="utf-8")
        return req_payload

    combined_objections: list[dict[str, Any]] = []
    counter = 1
    for role in ("prosecutor", "public_defender"):
        sys_prompt, usr_prompt, schema_name = build_prompt(
            role,
            mode=mode,
            law=law_text,
            plan=plan,
            bailiff_evidence_audit=evidence_audit,
        )
        try:
            res = client.call(
                role=role,
                system_prompt=sys_prompt,
                user_prompt=usr_prompt,
                schema_name=schema_name,
                response_factory=factory,
            )
        except HostDelegationRequired as exc:
            req_target = target.with_name(f"{stem}.host_challenge_request.json")
            req_payload = {
                "plan_id": plan["plan_id"],
                "status": "awaiting_host_review",
                "request_path": str(req_target),
                "target_challenge_path": str(target),
                "bailiff_evidence_audit": evidence_audit,
                "prompts": [exc.packet],
                "objections": [],
            }
            req_target.write_text(json.dumps(req_payload, indent=2) + "\n", encoding="utf-8")
            return req_payload
        for obj in res.get("objections", []):
            item_obj = dict(obj)
            item_obj["role"] = role
            item_obj["id"] = f"OBJ-{counter}"
            counter += 1
            combined_objections.append(item_obj)

    merged = validate_schema(
        {"plan_id": plan["plan_id"], "objections": combined_objections},
        "challenge",
    )
    target.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
    return merged


def record_challenge(
    plan_path: str | Path,
    challenge_json_path: str | Path,
    out_path: str | Path | None = None,
) -> dict[str, Any]:
    """Validate and persist a host-agent generated challenge JSON."""
    p_path = Path(plan_path)
    plan = compile_plan_file(p_path)
    raw = json.loads(Path(challenge_json_path).read_text(encoding="utf-8"))
    if isinstance(raw, list):
        raw = {"plan_id": plan["plan_id"], "objections": raw}
    raw.setdefault("plan_id", plan["plan_id"])
    if raw.get("plan_id") != plan["plan_id"]:
        raise ValueError(f"Challenge plan_id '{raw.get('plan_id')}' does not match '{plan['plan_id']}'.")
    normalized_objs: list[dict[str, Any]] = []
    for idx, obj in enumerate(raw.get("objections", []), start=1):
        entry = dict(obj)
        entry["id"] = f"OBJ-{idx}"
        normalized_objs.append(entry)
    merged = validate_schema({"plan_id": plan["plan_id"], "objections": normalized_objs}, "challenge")

    stem = p_path.stem.split(".")[0]
    target = Path(out_path) if out_path is not None else p_path.with_name(f"{stem}.challenge.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
    return merged


def _validate_rebuttal_against_challenge(
    plan: dict[str, Any],
    challenge_data: dict[str, Any],
    rebuttal: dict[str, Any],
) -> None:
    if rebuttal.get("plan_id") != plan.get("plan_id"):
        raise RebuttalValidationError(
            f"Rebuttal plan_id '{rebuttal.get('plan_id')}' does not match '{plan.get('plan_id')}'."
        )

    known_evidence = {ev["id"] for ev in plan.get("evidence", [])}
    responses_by_obj = {resp["objection_id"]: resp for resp in rebuttal.get("responses", [])}

    for obj in challenge_data.get("objections", []):
        oid = obj["id"]
        if oid not in responses_by_obj:
            raise RebuttalValidationError(
                f"Rebuttal is missing response for challenge objection '{oid}'."
            )
        resp = responses_by_obj[oid]
        if resp["stance"] == "defend":
            unknown = [eid for eid in resp.get("evidence_ids", []) if eid not in known_evidence]
            if unknown:
                raise RebuttalValidationError(
                    f"Rebuttal to '{oid}' cites unknown evidence_ids: {unknown}"
                )


def _finalize_verdict(
    plan_path: Path,
    plan: dict[str, Any],
    rebuttal: dict[str, Any],
    evidence_audit: list[dict[str, Any]],
    verdict: dict[str, Any],
    law_dir: str | Path,
    out_path: str | Path | None = None,
    docket_path: str | Path | None = None,
) -> dict[str, Any]:
    gated = _enforce_bailiff_gate(plan, rebuttal, evidence_audit, verdict)

    if gated.get("overall") != "rejected":
        for prec in gated.get("new_precedents", []):
            record_court_precedent(
                law_dir=law_dir,
                precedent_id=prec["id"],
                delegation_ref=prec["delegation_ref"],
                holding=prec["holding"],
                scope=prec["scope"],
            )

    stem = plan_path.stem.split(".")[0]
    target = Path(out_path) if out_path is not None else plan_path.with_name(f"{stem}.verdict.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(gated, indent=2) + "\n", encoding="utf-8")

    if docket_path is not None and gated.get("overall") in ("approved", "approved_with_conditions"):
        create_docket_from_plan(
            plan_path=plan_path,
            docket_path=docket_path,
            verdict_path=target,
        )
    return gated


def judge(
    plan_path: str | Path,
    rebuttal_path: str | Path,
    challenge_path: str | Path,
    law_dir: str | Path,
    client: CourtClient,
    out_path: str | Path | None = None,
    repo_root: str | Path | None = None,
    source_lookup: dict[str, str] | None = None,
    response_factory: Callable[..., Any] | None = None,
    docket_path: str | Path | None = None,
    full_law: bool = False,
) -> dict[str, Any]:
    """Run the Plan Judge over a plan, its challenges, and rebuttals."""
    p_path = Path(plan_path)
    plan = compile_plan_file(p_path)
    rebuttal = compile_rebuttal_file(rebuttal_path)
    challenge_data = validate_schema(
        json.loads(Path(challenge_path).read_text(encoding="utf-8")),
        "challenge",
    )

    _validate_rebuttal_against_challenge(plan, challenge_data, rebuttal)

    mode = plan.get("mode", "pipeline")
    law_text = _load_plan_law(plan, law_dir, full_law=full_law)
    root = _infer_repo_root(p_path, law_dir=law_dir, repo_root=repo_root)
    evidence_audit = _verify_plan_evidence(plan, repo_root=root, source_lookup=source_lookup)

    factory = response_factory or (default_mock_factory if client.provider == "mock" else None)

    if client.provider == "host" and factory is None and client.sampling_fn is None:
        bad_by_item = _find_unverified_item_citations(plan, rebuttal, evidence_audit)
        if bad_by_item:
            stub = {
                "plan_id": plan["plan_id"],
                "overall": "rejected",
                "item_rulings": [],
                "binding_conditions": [],
                "new_precedents": [],
            }
            return _finalize_verdict(
                p_path, plan, rebuttal, evidence_audit, stub, law_dir, out_path=out_path, docket_path=docket_path
            )

        stem = p_path.stem.split(".")[0]
        target = Path(out_path) if out_path is not None else p_path.with_name(f"{stem}.verdict.json")
        target.parent.mkdir(parents=True, exist_ok=True)
        sys_prompt, usr_prompt, schema_name = build_prompt(
            "plan_judge",
            mode=mode,
            law=law_text,
            plan=plan,
            bailiff_evidence_audit=evidence_audit,
            challenge=challenge_data,
            rebuttal=rebuttal,
        )
        req_target = target.with_name(f"{stem}.host_judge_request.json")
        req_payload = {
            "plan_id": plan["plan_id"],
            "status": "awaiting_host_review",
            "overall": "awaiting_host_review",
            "request_path": str(req_target),
            "target_verdict_path": str(target),
            "bailiff_evidence_audit": evidence_audit,
            "prompt": {
                "role": "plan_judge",
                "schema_name": schema_name,
                "system_prompt": sys_prompt,
                "user_prompt": blind_payload(usr_prompt),
            },
            "instructions": (
                "Evaluate the prompt in a fresh isolated subagent (no prior coding context) and submit "
                "the JSON verdict via `courtroom plan record-verdict`."
            ),
        }
        req_target.write_text(json.dumps(req_payload, indent=2) + "\n", encoding="utf-8")
        return req_payload

    sys_prompt, usr_prompt, schema_name = build_prompt(
        "plan_judge",
        mode=mode,
        law=law_text,
        plan=plan,
        bailiff_evidence_audit=evidence_audit,
        challenge=challenge_data,
        rebuttal=rebuttal,
    )
    verdict = client.call(
        role="plan_judge",
        system_prompt=sys_prompt,
        user_prompt=usr_prompt,
        schema_name=schema_name,
        response_factory=factory,
    )
    return _finalize_verdict(
        p_path,
        plan,
        rebuttal,
        evidence_audit,
        verdict,
        law_dir,
        out_path=out_path,
        docket_path=docket_path,
    )


def record_verdict(
    plan_path: str | Path,
    verdict_json_path: str | Path,
    rebuttal_path: str | Path,
    challenge_path: str | Path,
    law_dir: str | Path,
    repo_root: str | Path | None = None,
    source_lookup: dict[str, str] | None = None,
    out_path: str | Path | None = None,
    docket_path: str | Path | None = None,
) -> dict[str, Any]:
    """Validate and persist a host-agent plan verdict, enforcing Bailiff hard-gates."""
    p_path = Path(plan_path)
    plan = compile_plan_file(p_path)
    rebuttal = compile_rebuttal_file(rebuttal_path)
    challenge_data = validate_schema(
        json.loads(Path(challenge_path).read_text(encoding="utf-8")),
        "challenge",
    )
    _validate_rebuttal_against_challenge(plan, challenge_data, rebuttal)
    root = _infer_repo_root(p_path, law_dir=law_dir, repo_root=repo_root)
    evidence_audit = _verify_plan_evidence(plan, repo_root=root, source_lookup=source_lookup)

    raw_verdict = json.loads(Path(verdict_json_path).read_text(encoding="utf-8"))
    raw_verdict.setdefault("plan_id", plan["plan_id"])
    verdict = validate_schema(raw_verdict, "verdict")
    return _finalize_verdict(
        p_path,
        plan,
        rebuttal,
        evidence_audit,
        verdict,
        law_dir,
        out_path=out_path,
        docket_path=docket_path,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Courtroom Step 1: Plan Hearing CLI.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    provider_choices = ["auto", "mock", "host", "bedrock", "anthropic", "openai", "openai_compat"]

    p_chal = sub.add_parser("challenge", help="Challenge a plan with Prosecutor & Public Defender.")
    p_chal.add_argument("--plan", required=True, help="Path to PLAN-NNN (.json, .md, .yaml)")
    p_chal.add_argument("--law-dir", required=True, help="Directory with Parts 0-3 law files")
    p_chal.add_argument("--out", help="Output path for PLAN-NNN.challenge.json")
    p_chal.add_argument("--repo-root", help="Repository root for AST/quote verification")
    p_chal.add_argument("--ledger", default=".courtroom_data/ledger.json")
    p_chal.add_argument("--cache-dir", default=".courtroom_data/cache")
    p_chal.add_argument("--budget-usd", type=float, default=5.0)
    p_chal.add_argument("--provider", default="auto", choices=provider_choices)
    p_chal.add_argument("--model", default=None)
    p_chal.add_argument("--full-law", action="store_true", help="Disable sparse law routing and assemble full law.")

    p_judge = sub.add_parser("judge", help="Judge a plan after rebuttal.")
    p_judge.add_argument("--plan", required=True)
    p_judge.add_argument("--rebuttal", required=True)
    p_judge.add_argument("--challenge", help="Path to .challenge.json (auto-inferred if omitted)")
    p_judge.add_argument("--law-dir", required=True)
    p_judge.add_argument("--out", help="Output path for PLAN-NNN.verdict.json")
    p_judge.add_argument("--repo-root", help="Repository root for AST/quote verification")
    p_judge.add_argument("--ledger", default=".courtroom_data/ledger.json")
    p_judge.add_argument("--cache-dir", default=".courtroom_data/cache")
    p_judge.add_argument("--budget-usd", type=float, default=5.0)
    p_judge.add_argument("--provider", default="auto", choices=provider_choices)
    p_judge.add_argument("--model", default=None)
    p_judge.add_argument("--docket", default=None, help="Optional path to auto-create Task Docket on approval.")
    p_judge.add_argument("--full-law", action="store_true", help="Disable sparse law routing and assemble full law.")

    p_rec_chal = sub.add_parser("record-challenge", help="Record host-agent generated challenge JSON.")
    p_rec_chal.add_argument("--plan", required=True)
    p_rec_chal.add_argument("--in", dest="in_path", required=True, help="Input challenge JSON path.")
    p_rec_chal.add_argument("--out", help="Output path for PLAN-NNN.challenge.json")

    p_rec_ver = sub.add_parser("record-verdict", help="Record host-agent generated verdict JSON with Bailiff gate.")
    p_rec_ver.add_argument("--plan", required=True)
    p_rec_ver.add_argument("--in", dest="in_path", required=True, help="Input verdict JSON path.")
    p_rec_ver.add_argument("--rebuttal", required=True)
    p_rec_ver.add_argument("--challenge", help="Path to .challenge.json (auto-inferred if omitted)")
    p_rec_ver.add_argument("--law-dir", required=True)
    p_rec_ver.add_argument("--out", help="Output path for PLAN-NNN.verdict.json")
    p_rec_ver.add_argument("--repo-root", help="Repository root for AST/quote verification")
    p_rec_ver.add_argument("--docket", default=None, help="Optional path to auto-create Task Docket on approval.")

    args = parser.parse_args(argv)
    if args.cmd == "record-challenge":
        res = record_challenge(args.plan, args.in_path, out_path=args.out)
        print(f"Recorded challenge: {len(res['objections'])} objection(s) for {res['plan_id']}.")
        return 0

    if args.cmd == "record-verdict":
        plan_p = Path(args.plan)
        chal_path = args.challenge or str(plan_p.with_name(f"{plan_p.stem.split('.')[0]}.challenge.json"))
        res = record_verdict(
            plan_path=args.plan,
            verdict_json_path=args.in_path,
            rebuttal_path=args.rebuttal,
            challenge_path=chal_path,
            law_dir=args.law_dir,
            repo_root=args.repo_root,
            out_path=args.out,
            docket_path=args.docket,
        )
        print(f"Plan verdict for {res['plan_id']}: overall={res['overall']}")
        return 0 if res["overall"] != "rejected" else 1

    prov, mod = resolve_provider_and_model(
        requested_provider=args.provider,
        requested_model=args.model,
        role_tier="judge",
    )
    client = CourtClient(
        ledger_path=args.ledger,
        cache_dir=args.cache_dir,
        budget_usd=args.budget_usd,
        model=mod,
        provider=prov,
    )

    if args.cmd == "challenge":
        res = challenge(
            plan_path=args.plan,
            law_dir=args.law_dir,
            client=client,
            out_path=args.out,
            repo_root=args.repo_root,
            full_law=args.full_law,
        )
        if res.get("status") == "awaiting_host_review":
            print(f"Host challenge request written -> {res['request_path']}")
            return 0
        print(f"Challenge recorded: {len(res['objections'])} objection(s) for {res['plan_id']}.")
        return 0

    plan_p = Path(args.plan)
    chal_path = args.challenge or str(plan_p.with_name(f"{plan_p.stem.split('.')[0]}.challenge.json"))
    res = judge(
        plan_path=args.plan,
        rebuttal_path=args.rebuttal,
        challenge_path=chal_path,
        law_dir=args.law_dir,
        client=client,
        out_path=args.out,
        repo_root=args.repo_root,
        docket_path=args.docket,
        full_law=args.full_law,
    )
    if res.get("status") == "awaiting_host_review":
        print(f"Host judge request written -> {res['request_path']}")
        return 0
    print(f"Plan verdict for {res['plan_id']}: overall={res['overall']}")
    return 0 if res["overall"] != "rejected" else 1


if __name__ == "__main__":
    raise SystemExit(main())
