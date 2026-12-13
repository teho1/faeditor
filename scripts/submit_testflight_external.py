#!/usr/bin/env python3
"""Add a processed iOS build to an external TestFlight group and submit it for Beta App Review.

Safe to re-run: steps that are already done are skipped, and the current
beta review state and public link are printed each time.

Environment:
  FAEDITOR_IOS_VERSION   marketing version, e.g. 1.0.1 (required)
  FAEDITOR_IOS_BUILD     build number, e.g. 10013 (required)
  FAEDITOR_BETA_GROUP    external group name (optional; default: the only external group)
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
from asc_api import find_app, request  # noqa: E402

BUNDLE_ID = "com.righthere.faeditor"


def log(message: str) -> None:
    print(message, flush=True)


def find_build(app_id: str, version: str, build_number: str) -> dict:
    builds = request(
        "GET",
        f"/v1/builds?filter[app]={app_id}&filter[version]={quote(build_number)}"
        f"&filter[preReleaseVersion.version]={quote(version)}&limit=5",
    ).get("data") or []
    if not builds:
        raise SystemExit(f"Build {version} ({build_number}) not found in App Store Connect")
    build = builds[0]
    state = (build.get("attributes") or {}).get("processingState")
    if state != "VALID":
        raise SystemExit(f"Build {version} ({build_number}) is {state}, not VALID")
    return build


def find_external_group(app_id: str, name: str) -> dict:
    groups = request("GET", f"/v1/apps/{app_id}/betaGroups?limit=50").get("data") or []
    external = [g for g in groups if not (g.get("attributes") or {}).get("isInternalGroup")]
    if name:
        external = [g for g in external if (g.get("attributes") or {}).get("name") == name]
    if len(external) != 1:
        names = [(g.get("attributes") or {}).get("name") for g in groups]
        raise SystemExit(f"Expected one external beta group (FAEDITOR_BETA_GROUP={name!r}); groups: {names}")
    return external[0]


def check_beta_metadata(app_id: str) -> None:
    """Beta App Review needs contact details and a test description; never invent them."""
    missing = []
    detail = request("GET", f"/v1/apps/{app_id}/betaAppReviewDetail").get("data") or {}
    attrs = detail.get("attributes") or {}
    for key in ("contactFirstName", "contactLastName", "contactEmail", "contactPhone"):
        if not attrs.get(key):
            missing.append(f"Beta App Review contact: {key}")
    localizations = request("GET", f"/v1/apps/{app_id}/betaAppLocalizations?limit=50").get("data") or []
    if not any((loc.get("attributes") or {}).get("feedbackEmail") for loc in localizations):
        missing.append("Test Information: feedback email")
    if not any((loc.get("attributes") or {}).get("description") for loc in localizations):
        missing.append("Test Information: beta app description")
    if missing:
        raise SystemExit("Fill in TestFlight → Test Information in App Store Connect first:\n  - "
                         + "\n  - ".join(missing))


def main() -> None:
    version = os.environ.get("FAEDITOR_IOS_VERSION", "").strip()
    build_number = os.environ.get("FAEDITOR_IOS_BUILD", "").strip()
    group_name = os.environ.get("FAEDITOR_BETA_GROUP", "").strip()
    if not version or not build_number:
        raise SystemExit("Set FAEDITOR_IOS_VERSION and FAEDITOR_IOS_BUILD")

    app = find_app(BUNDLE_ID)
    if app is None:
        raise SystemExit(f"No App Store Connect app for {BUNDLE_ID}")
    build = find_build(app["id"], version, build_number)
    group = find_external_group(app["id"], group_name)
    group_label = (group.get("attributes") or {}).get("name")
    log(f"Build {version} ({build_number}) id={build['id']}; external group {group_label!r} id={group['id']}")

    check_beta_metadata(app["id"])

    in_group = request("GET", f"/v1/betaGroups/{group['id']}/relationships/builds?limit=200").get("data") or []
    if any(item.get("id") == build["id"] for item in in_group):
        log("Build is already in the group")
    else:
        request(
            "POST",
            f"/v1/betaGroups/{group['id']}/relationships/builds",
            {"data": [{"type": "builds", "id": build["id"]}]},
        )
        log("Added build to the group")

    existing = request("GET", f"/v1/builds/{build['id']}/betaAppReviewSubmission", fatal=False)
    submission = existing.get("data") if isinstance(existing, dict) else None
    if submission:
        log("Beta App Review submission already exists")
    else:
        submission = request(
            "POST",
            "/v1/betaAppReviewSubmissions",
            {
                "data": {
                    "type": "betaAppReviewSubmissions",
                    "relationships": {"build": {"data": {"type": "builds", "id": build["id"]}}},
                }
            },
        )["data"]
        log("Submitted build for Beta App Review")
    log(f"Beta review state: {(submission.get('attributes') or {}).get('betaReviewState')}")

    attrs = (request("GET", f"/v1/betaGroups/{group['id']}").get("data") or {}).get("attributes") or {}
    if not attrs.get("publicLinkEnabled"):
        attrs = request(
            "PATCH",
            f"/v1/betaGroups/{group['id']}",
            {"data": {"type": "betaGroups", "id": group["id"], "attributes": {"publicLinkEnabled": True}}},
        )["data"]["attributes"]
        log("Enabled the group's public link")
    log(f"Public link: {attrs.get('publicLink')}")


if __name__ == "__main__":
    main()
