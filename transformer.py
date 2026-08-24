"""
transformer.py
--------------
Pure-logic module that converts flat CSV row data into the structured JSON
formats expected by dbo.insights and dbo.plans.
"""

import re
import json
from typing import Any


# ---------------------------------------------------------------------------
# Helpers — parse the numbered-list patterns found in the CSV
# ---------------------------------------------------------------------------

def parse_keywords(text: str) -> list[str]:
    """
    Parse keyword strings like "1)Enterprise Stability  2)Discount Strategy 3)Risk"
    into a clean list: ["Enterprise Stability", "Discount Strategy", "Risk"]
    """
    if not text or str(text).strip() == "":
        return []
    text = str(text)
    # Split on patterns like "1)", "2)", etc.
    parts = re.split(r'\d+\)', text)
    return [p.strip() for p in parts if p.strip()]


def parse_numbered_items(text: str) -> list[str]:
    """
    Parse items from text using multiple format strategies:
      - "1) Item. 2) Item."   (numbered with parentheses)
      - "1. Item  2. Item"    (numbered with dots)
      - "Item; Item; Item"    (semicolon-separated)
      - "Item\nItem\nItem"    (newline-separated)
      - "Item, Item, Item"    (comma-separated, last resort)
    Returns a list of clean strings.
    """
    if not text or str(text).strip() == "":
        return []
    text = str(text).strip()

    # Strategy 1: numbered with parentheses  "1) ... 2) ..."
    if re.search(r'\d+\)', text):
        parts = re.split(r'\d+\)\s*', text)
        result = [p.strip().rstrip('.').strip() for p in parts if p.strip()]
        if result:
            return result

    # Strategy 2: numbered with dots  "1. ... 2. ..."
    if re.search(r'\d+\.\s', text):
        parts = re.split(r'\d+\.\s+', text)
        result = [p.strip().rstrip('.').strip() for p in parts if p.strip()]
        if result:
            return result

    # Strategy 3: semicolon-separated
    if ';' in text:
        parts = text.split(';')
        result = [p.strip().rstrip('.').strip() for p in parts if p.strip()]
        if len(result) > 1:
            return result

    # Strategy 4: newline-separated
    if '\n' in text:
        parts = text.split('\n')
        result = [p.strip().rstrip('.').strip() for p in parts if p.strip()]
        if len(result) > 1:
            return result

    # Strategy 5: comma-separated (only if results in 2+ items)
    if ',' in text:
        parts = text.split(',')
        result = [p.strip().rstrip('.').strip() for p in parts if p.strip()]
        if len(result) > 1:
            return result

    # Fallback: return the whole text as a single item
    cleaned = text.strip().rstrip('.').strip()
    return [cleaned] if cleaned else []


def _safe_str(val: Any) -> str:
    """Return empty string for NaN / None, otherwise str."""
    if val is None:
        return ""
    s = str(val)
    if s.lower() == "nan":
        return ""
    return s.strip()


# ---------------------------------------------------------------------------
# Builders — one function per JSON blob
# ---------------------------------------------------------------------------

def build_metadata(row: dict) -> dict:
    """
    Build the `metadata` JSON column for dbo.insights.

    Maps:
      - focus_areas  ← Key words (parsed)
      - issue        ← Insight (first sentence or full text)
      - root_cause   ← Key Details (items joined with '; ')
      - impact       ← Impact Insight
      - metrics      ← Impact Insight: Key Details (parsed into list)
      - summary      ← Operational Insights
    """
    keywords = parse_keywords(_safe_str(row.get("Key words", "")))
    key_details = parse_numbered_items(_safe_str(row.get("Key Details", "")))
    impact_key_details = parse_numbered_items(
        _safe_str(row.get("Impact Insight: Key Details", ""))
    )

    # Build root_cause as semicolon-separated string
    root_cause = "; ".join(key_details) if key_details else ""

    return {
        "data": {
            "focus_areas": keywords,
            "issue": _safe_str(row.get("Insight", "")),
            "root_cause": root_cause,
            "impact": _safe_str(row.get("Impact Insight", "")),
            "metrics": impact_key_details,
            "recommendation": "",
            "actions": []
        },
        "summary": _safe_str(row.get("Operational Insights", ""))
    }


def build_potential_loss(row: dict) -> dict:
    """
    Build the `potential_loss` JSON column for dbo.insights.

    Maps:
      - summary        ← Impact Insight text
      - potential_loss  ← Impact Insight: Key Details (parsed into list)
    """
    impact = _safe_str(row.get("Impact Insight", ""))
    impact_details = parse_numbered_items(
        _safe_str(row.get("Impact Insight: Key Details", ""))
    )

    return {
        "summary": impact,
        "potential_loss": impact_details
    }


def build_tags(row: dict) -> list[str]:
    """Build the tags JSON array from Key words."""
    return parse_keywords(_safe_str(row.get("Key words", "")))


def _parse_scenario_text(scenario_text: str) -> dict:
    """
    Parse a mitigation scenario string like:
      "Scenario: <heading>. Action Items: 1) ... 2) ... 3) ..."
    into the structured plan JSON.
    """
    if not scenario_text or str(scenario_text).strip() == "":
        return {}

    scenario_text = _safe_str(scenario_text)

    # Extract heading (text after "Scenario:" up to "Action Items:")
    heading = ""
    short_summary = ""
    heading_match = re.search(
        r'Scenario:\s*(.+?)(?:\.\s*Action Items:|Action Items:)',
        scenario_text,
        re.IGNORECASE | re.DOTALL
    )
    if heading_match:
        heading = heading_match.group(1).strip().rstrip('.')
        short_summary = heading
    else:
        # Fallback: use the whole text as heading
        heading = scenario_text[:200]
        short_summary = heading

    # Extract action items
    actions_text = ""
    actions_match = re.search(
        r'Action Items:\s*(.+)',
        scenario_text,
        re.IGNORECASE | re.DOTALL
    )
    if actions_match:
        actions_text = actions_match.group(1).strip()

    action_items = parse_numbered_items(actions_text)

    actions = []
    for item in action_items:
        # Derive a short name from the action item (first few words)
        name = _derive_action_name(item)
        actions.append({
            "name": name,
            "action_type": "Action",
            "description": item
        })

    return {
        "heading": heading,
        "short_summary": short_summary,
        "actions": actions
    }


def _derive_action_name(description: str) -> str:
    """
    Create a short action name from the description.
    Takes the text up to the first verb phrase or first ~6 words.
    """
    if not description:
        return "Action"
    # Take first meaningful portion
    words = description.split()
    name = " ".join(words[:6])
    if len(words) > 6:
        name += "..."
    return name


def build_plan(scenario_text: str) -> str:
    """Build a plan JSON string from a mitigation scenario CSV cell."""
    plan_dict = _parse_scenario_text(scenario_text)
    if not plan_dict:
        return "{}"
    return json.dumps(plan_dict, indent=2)


# ---------------------------------------------------------------------------
# Top-level row transformer
# ---------------------------------------------------------------------------

def transform_row(row: dict, category: int = 2,
                  category_name: str = "Operational Insights") -> dict:
    """
    Transform a single CSV row dict into the two database record dicts.

    Returns:
        {
            "insight_record": { ... fields for dbo.insights ... },
            "plan_record":    { ... fields for dbo.plans   ... }
        }
    """
    metadata = build_metadata(row)
    potential_loss = build_potential_loss(row)
    tags = build_tags(row)

    insight_record = {
        "insight": _safe_str(row.get("Insight", "")),
        "metadata": json.dumps(metadata, indent=2),
        "category": category,
        "priority": _safe_str(row.get("Severity", "Medium")),
        "tags": json.dumps(tags),
        "bookmarks": 0,
        "potential_loss": json.dumps(potential_loss, indent=2),
        "category_name": category_name,
    }

    plan1_text = _safe_str(row.get("Mitigation Scenario 1", ""))
    plan2_text = _safe_str(row.get("Mitigation Scenario 2", ""))

    plan_record = {
        "Insights": _safe_str(row.get("Insight", "")),
        "Plan1": build_plan(plan1_text),
        "Plan2": build_plan(plan2_text),
    }

    return {
        "insight_record": insight_record,
        "plan_record": plan_record,
    }
