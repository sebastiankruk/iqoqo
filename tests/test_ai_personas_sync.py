# Copyright (C) 2026 Sebastian Ryszard Kruk (dev@kruk.me)
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.
"""Regression guards ensuring developer AI personas stay synchronized with the active release stream."""

from __future__ import annotations

import json
import pathlib

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent

STANDARD_GEMS: tuple[str, ...] = (
    ".gemini/gems/information-architect-ontologist.md",
    ".gemini/gems/launch-and-growth.md",
    ".gemini/gems/product-manager.md",
    ".gemini/gems/quality-assurance.md",
    ".gemini/gems/security-and-stability.md",
    ".gemini/gems/site-reliability-engineering.md",
    ".gemini/gems/software-engineer.md",
    ".gemini/gems/technical-communications.md",
    ".gemini/gems/ux-expert.md",
)

STANDARD_SKILLS: tuple[str, ...] = (
    ".agent/skills/mobile-capacitor-expert/SKILL.md",
    ".agent/skills/implementation-expert/SKILL.md",
    ".agent/skills/test-craftsman/SKILL.md",
    ".agent/skills/product-manager/SKILL.md",
    ".agent/skills/devops-observability-expert/SKILL.md",
    ".agent/skills/tech-comm-expert/SKILL.md",
    ".agent/skills/ontologist-expert/SKILL.md",
    ".agent/skills/growth-strategist/SKILL.md",
    ".agent/skills/security-auditor/SKILL.md",
    ".agent/skills/iqoqo-ux-auditor/SKILL.md",
    ".agent/skills/planning-expert/SKILL.md",
)

REVIEW_PERSONAS: tuple[str, ...] = (
    ".gemini/gems/code-review-partner.md",
    ".agent/skills/code-reviewer/SKILL.md",
)

ALL_HARMONIZED_PERSONAS: tuple[str, ...] = STANDARD_GEMS + STANDARD_SKILLS + REVIEW_PERSONAS

STALE_MARKERS: tuple[str, ...] = (
    "## Upcoming (v1.0.3",
    "active **v1.0.3**",
    "next 0.9.x",
    "before 1.0.0",
)


def _active_minor_series() -> str:
    """Return the active ``v<major>.<minor>`` release stream derived from ``package.json``."""
    pkg = json.loads((REPO_ROOT / "package.json").read_text(encoding="utf-8"))
    version = str(pkg["version"])
    parts = version.split(".")
    assert len(parts) >= 2, f"Unexpected package.json version format: {version}"
    return f"v{parts[0]}.{parts[1]}"


def test_all_harmonized_personas_reference_active_release_stream() -> None:
    """All 22 target Gems and Skills must reflect the active minor release stream and Valkey 8."""
    active_series = _active_minor_series()
    failures: list[str] = []

    for rel_path in ALL_HARMONIZED_PERSONAS:
        path = REPO_ROOT / rel_path
        if not path.is_file():
            failures.append(f"{rel_path}: missing file")
            continue
        text = path.read_text(encoding="utf-8")
        if active_series not in text:
            failures.append(f"{rel_path}: missing active release stream '{active_series}'")
        if "Valkey" not in text:
            failures.append(f"{rel_path}: missing 'Valkey' runtime reference")
        for marker in STALE_MARKERS:
            if marker in text:
                failures.append(f"{rel_path}: contains stale marker '{marker}'")

    assert not failures, "AI persona synchronization drift detected:\n  " + "\n  ".join(failures)


def test_standard_personas_include_current_state_and_upcoming_sections() -> None:
    """All 20 standard Gems and Skills must preserve Current State and Upcoming headings."""
    failures: list[str] = []

    for rel_path in STANDARD_GEMS + STANDARD_SKILLS:
        text = (REPO_ROOT / rel_path).read_text(encoding="utf-8")
        if "## Current State" not in text:
            failures.append(f"{rel_path}: missing '## Current State'")
        if "## Upcoming (" not in text:
            failures.append(f"{rel_path}: missing '## Upcoming ('")

    assert not failures, "Standard AI personas missing required sections:\n  " + "\n  ".join(failures)


def test_ai_tools_harmonizer_does_not_hardcode_legacy_plan_path() -> None:
    """The harmonizer meta-skill must not hardcode the retired 1.0.x release plan path."""
    harmonizer = REPO_ROOT / ".agent/skills/ai-tools-harmonizer/SKILL.md"
    text = harmonizer.read_text(encoding="utf-8")
    assert "1.0.x-release-plan.md" not in text, "ai-tools-harmonizer still hardcodes 1.0.x-release-plan.md"
    assert ".context/notes/plan/" in text, "ai-tools-harmonizer must reference .context/notes/plan/"
