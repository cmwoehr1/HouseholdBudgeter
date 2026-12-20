"""The people in the household, who owns each account, and the income lines that follow from them.

Each person has a name and the employers whose deposits count as their income. An account belongs to one
person, or to two or more (a joint account). The home screen, the Income table, and the savings figures are
split by person, plus Joint for joint accounts and for outside money in that isn't anyone's paycheck.
"""
import uuid

from config import JOINT, JOINT_COLORS, PERSON_COLORS, TRANSFER

INCOME_PREFIX = "Income: "
JOINT_INCOME = INCOME_PREFIX + JOINT


def people(data):
    return data["people"]


def person(data, person_id):
    return next((p for p in data["people"] if p["id"] == person_id), None)


def names(data):
    return [p["name"] for p in data["people"]]


def groups(data):
    """The sections accounts are split into: each person, then Joint once the household has two people."""
    return names(data) + ([JOINT] if len(data["people"]) > 1 else [])


def earners(data):
    """The income lines, in order: each person, then Joint (outside money in)."""
    return names(data) + [JOINT]


def group_of(data, a):
    """The section an account shows under: its owner's name, or Joint when it has two or more owners."""
    owners = [p for p in (person(data, i) for i in a.get("owners", [])) if p]
    if len(owners) == 1:
        return owners[0]["name"]
    return JOINT


def owner_label(data, a):
    """"Alex", or "Alex & Sam" for a joint account, for lists that show who owns what."""
    owners = [p["name"] for p in (person(data, i) for i in a.get("owners", [])) if p]
    return " & ".join(owners) if owners else "No owner"


def income_label(name):
    return INCOME_PREFIX + name


def income_labels(data):
    return [income_label(n) for n in earners(data)]


def is_income(category):
    return category.startswith(INCOME_PREFIX)


def earner_of(category):
    """"Income: Alex" -> "Alex"."""
    return category[len(INCOME_PREFIX):]


def incomes(data):
    """{name: employer keywords} for spotting paychecks."""
    return {p["name"]: p.get("employers", []) for p in data["people"]}


def colors(data):
    """{earner: (light, deep)} for the Income table and the Summary's income cells."""
    out = {n: PERSON_COLORS[i % len(PERSON_COLORS)] for i, n in enumerate(names(data))}
    out[JOINT] = JOINT_COLORS
    return out


def _clean_name(data, name, person_id=None):
    name = " ".join((name or "").split())
    if not name:
        raise ValueError("Give the person a name.")
    if name.lower() in (JOINT.lower(), TRANSFER.lower()) or "&" in name:
        raise ValueError(f"Pick a different name; “{name}” is used by the app.")
    if any(p["name"].lower() == name.lower() and p["id"] != person_id for p in data["people"]):
        raise ValueError(f"There's already someone called {name}.")
    return name


def add_person(data, name, employers=()):
    p = {"id": uuid.uuid4().hex[:8], "name": _clean_name(data, name),
         "employers": [e.strip() for e in employers if e.strip()]}
    data["people"].append(p)
    return p


def update_person(data, person_id, name, employers):
    """Renames a person (their past income keeps up) and sets their employers."""
    p = person(data, person_id)
    new = _clean_name(data, name, person_id)
    if new != p["name"]:
        old_label, new_label = income_label(p["name"]), income_label(new)
        for t in data["transactions"]:
            if t["category"] == old_label:
                t["category"] = new_label
        p["name"] = new
    p["employers"] = [e.strip() for e in employers if e.strip()]
    return p


def remove_person(data, person_id):
    """Removes someone added by mistake. Anyone with accounts or past income stays, so history adds up."""
    p = person(data, person_id)
    owned = [a["name"] for a in data["accounts"] if person_id in a.get("owners", [])]
    if owned:
        raise ValueError(f"{p['name']} still owns {', '.join(owned)}. Change those accounts' owners first.")
    if any(t["category"] == income_label(p["name"]) for t in data["transactions"]):
        raise ValueError(f"{p['name']} has income in past months, so removing them would change those totals.")
    data["people"].remove(p)
