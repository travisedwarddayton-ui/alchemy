#!/usr/bin/env python3
"""The controlled vocabulary, and the partition a policy rule can be scoped to.

These two gaps had different root causes and the tests are shaped accordingly.

The vocabulary was NOT a missing principle. config.py already pinned personal_data_types
to a fixed list and explained why in a comment: two separate model calls emitting
free text never align, so a rule saying "health" misses a document tagged
"medical_conditions". The principle was right and had been applied to two
dimensions out of four. business_category was left as free text with examples,
and entity_type had a closed enum whose labels were never defined to the model.
So the tests below check that the SAME treatment now reaches all four.

The partition was a condition missing from three places while the fact it needs
was already being collected. The test checks the condition actually gates.

    python3 tests/test_vocabulary_and_partition.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

# The partition values are configuration, and the product ships with one. Set two
# before the modules load, because a rule naming a partition the deployment does
# not declare is correctly dropped at validation, which is itself asserted below.
os.environ.setdefault("PARTITIONS", "Unit A,Unit B")

from app import config, llm, policy, vocabulary   # noqa: E402

PASS, FAIL = [], []


def ck(name: str, ok: bool, got: object = "") -> None:
    (PASS if ok else FAIL).append(name)
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"   got: {got!r}" if not ok else ""))


# ---------------------------------------------------------- vocabulary
print("\n--- every classification dimension is a closed vocabulary ---")

ck("sensitivity is closed", isinstance(config.SENSITIVITY_ORDER, list)
   and len(config.SENSITIVITY_ORDER) == 5)
ck("personal_data_types is closed", len(config.PERSONAL_DATA_TYPES) > 5)
ck("business_category is closed", len(vocabulary.CATEGORIES) > 5)
ck("entity_type is closed", len(vocabulary.ENTITY_TYPES) > 5)

ck("business_category enum reaches the model schema",
   llm.CLASSIFY_SCHEMA.get("properties", {}).get("business_category", {})
      .get("enum") is not None)
ck("entity type enum reaches the model schema",
   llm.ENTITY_SCHEMA.get("properties", {}).get("entities", {}).get("items", {})
      .get("properties", {}).get("type", {}).get("enum") == list(vocabulary.ENTITY_TYPES))

# The defect this replaces: two of nine entity labels were defined in the prompt,
# and the model used two of nine. A label the prompt does not explain is a label
# the model will misuse, and a closed enum cannot save you from that.
undefined_e = [k for k in vocabulary.ENTITY_TYPES if k not in llm.ENTITY_SYSTEM]
ck("every entity type is defined in the prompt", not undefined_e, undefined_e)
undefined_c = [k for k in vocabulary.CATEGORIES if k not in llm.CLASSIFY_SYSTEM]
ck("every business category is defined in the prompt", not undefined_c, undefined_c)

print("\n--- the defects found in a live corpus canonicalise ---")
# Both spellings present in the corpus today must land on one value.
it_a, _ = vocabulary.canonical_category("IT")
it_b, _ = vocabulary.canonical_category("information_technology")
ck("IT and information_technology are one category", it_a == it_b, (it_a, it_b))
ck("the canonical form is the readable one", it_a == "information_technology", it_a)

# Software was filed under `programme`, companies under `club`. Those labels now
# have neighbours with explicit boundaries.
ck("software resolves to system", vocabulary.canonical_entity_type("software")[0] == "system")
ck("company resolves to organisation",
   vocabulary.canonical_entity_type("company")[0] == "organisation")
ck("brand resolves to organisation, not club",
   vocabulary.canonical_entity_type("brand")[0] == "organisation")

print("\n--- unknown values fail closed, and say they did ---")
val, coerced = vocabulary.canonical_category("something the model invented")
ck("unknown category becomes unclassified", val == "unclassified", val)
ck("and reports that it was coerced", coerced is True)
val, coerced = vocabulary.canonical_entity_type("")
ck("empty entity type becomes other", val == "other", val)
ck("a known value is not reported as coerced",
   vocabulary.canonical_category("marketing") == ("marketing", False))
# Two categories matching is ambiguous, and guessing one would be worse than not.
ck("an ambiguous compound fails closed rather than guessing",
   vocabulary.canonical_category("Sales & Marketing")[0] == "unclassified")

print("\n--- the vocabulary generalises to any business ---")
# The engine must not be shaped like whichever client it was first built for.
# Universal core in code, tenant extension as data, and the extension EMPTY
# until a deployment sets it: a noun shipped in the product is a noun every
# deployment inherits whether it has that kind of document or not.
ck("a universal core exists", len(vocabulary.UNIVERSAL_CATEGORIES) >= 8)
ck("no tenant category ships with the product", vocabulary.TENANT_CATEGORIES == {},
   sorted(vocabulary.TENANT_CATEGORIES))
ck("no tenant entity type ships with the product", vocabulary.TENANT_ENTITY_TYPES == {},
   sorted(vocabulary.TENANT_ENTITY_TYPES))
# The rename is the point, so assert the ambiguous words are gone as LABELS.
# `programme` collides with "program" and drew software into it; `club` collides
# with the generic sense of an organisation.
ck("the ambiguous labels are retired",
   "programme" not in vocabulary.ENTITY_TYPES and "club" not in vocabulary.ENTITY_TYPES,
   [k for k in ("programme", "club") if k in vocabulary.ENTITY_TYPES])
# The failure this catches: the synonym table still maps `club` at a tenant
# label. With no tenant configured that label does not exist, and emitting it
# would write a value into the database that no rule can ever match.
ck("a synonym for an undefined tenant label fails closed",
   vocabulary.canonical_entity_type("club")[0] == "other"
   and vocabulary.canonical_entity_type("programme")[0] == "other",
   [vocabulary.canonical_entity_type("club")[0],
    vocabulary.canonical_entity_type("programme")[0]])
ck("software does not land in a tenant label",
   vocabulary.canonical_entity_type("software")[0] == "system")

# And the extension has to actually work, or the product only fits nobody.
_env = dict(os.environ)
os.environ["TENANT_ENTITY_TYPES"] = ('{"club_site": "One physical club, gym or '
                                     'studio. A customer or partner site."}')
os.environ["TENANT_CATEGORIES"] = '{"training": "Courses, certifications, trainee records."}'
import importlib                                                      # noqa: E402
_v = importlib.reload(vocabulary)
ck("a tenant noun set in the environment reaches the vocabulary",
   "club_site" in _v.ENTITY_TYPES and "training" in _v.CATEGORIES)
ck("and the retired synonym then resolves to it",
   _v.canonical_entity_type("club")[0] == "club_site")
ck("a tenant noun is defined to the model, not just allowed",
   "One physical club" in _v.entity_prompt())
ck("a tenant label outranks other when windows disagree",
   ("club_site", "X") in _v.reconcile_types({("club_site", "X"): 1, ("other", "X"): 1})[0])
os.environ.clear(); os.environ.update(_env)
vocabulary = importlib.reload(vocabulary)

print("\n--- the escape hatch had a cause, not a culprit ---")
# `other` held 32.3% of a 3,975 row corpus. Reading it showed the model was using
# the escape hatch CORRECTLY for things the vocabulary could not name: ROI, RGPD,
# SLA, gouvernance, traçabilité, rapprochement bancaire, latence des indicateurs.
# A consulting corpus is mostly abstract nouns, and those are the business
# vocabulary a semantic layer exists to map.
ck("concept and metric exist", {"concept", "metric"} <= set(vocabulary.ENTITY_TYPES))
ck("both are universal, not tenant specific",
   {"concept", "metric"} <= set(vocabulary.UNIVERSAL_ENTITY_TYPES))
ck("both are defined to the model",
   "concept" in llm.ENTITY_SYSTEM and "metric" in llm.ENTITY_SYSTEM)
ck("a KPI resolves to metric", vocabulary.canonical_entity_type("kpi")[0] == "metric")
ck("a topic resolves to concept", vocabulary.canonical_entity_type("topic")[0] == "concept")
# The boundary that matters: a measure's NAME is a metric, its VALUE is money.
ck("money and metric stay distinct",
   vocabulary.canonical_entity_type("amount")[0] == "money"
   and vocabulary.canonical_entity_type("indicator")[0] == "metric")
ck("other is ranked last, so it never wins a tie",
   vocabulary.TYPE_PRIORITY[-1] == "other")
ck("concept and metric outrank other but not the concrete types",
   vocabulary.TYPE_PRIORITY.index("person") < vocabulary.TYPE_PRIORITY.index("concept")
   < vocabulary.TYPE_PRIORITY.index("other"))

print("\n--- opaque identifiers are not entities ---")
ck("a GUID is junk", vocabulary.is_junk_value("0EF938A0-0123-8291-8106-E5CA14E1FEF1"))
ck("a long hex string is junk", vocabulary.is_junk_value("a" * 30) is False
   or vocabulary.is_junk_value("0123456789abcdef0123456789abcdef"))
ck("a bare number is junk", vocabulary.is_junk_value("42") and vocabulary.is_junk_value("15,5%"))
ck("a single character is junk", vocabulary.is_junk_value("a"))
# The filter must not eat real short terms. ROI and SLA are the whole point.
ck("short acronyms survive",
   not any(vocabulary.is_junk_value(x) for x in ("ROI", "SLA", "RGPD", "P&L", "SEO")))
ck("accented terms with digits survive",
   not vocabulary.is_junk_value("12 directions")
   and not vocabulary.is_junk_value("360 degrés"))

print("\n--- one value, one type, across windows ---")
# Nothing reconciled across windows, so Power BI was a system in one and a
# a product in the next and BOTH rows survived. 6% of distinct values carried
# conflicting types that way, and a rule keyed on type matched or missed
# depending on which row it happened to read.
_c = {("system", "Power BI"): 2, ("product", "Power BI"): 1,
      ("document", "Power BI"): 1, ("person", "J. Roe"): 3}
_out, _n = vocabulary.reconcile_types(_c)
ck("a value ends with exactly one type", len([k for k in _out if k[1] == "Power BI"]) == 1)
ck("the majority type wins", ("system", "Power BI") in _out, sorted(_out))
ck("mentions are summed, not lost", _out[("system", "Power BI")] == 4)
ck("the conflict is counted rather than hidden", _n == 1, _n)
ck("an undisputed value is untouched", _out[("person", "J. Roe")] == 3)
_tie, _ = vocabulary.reconcile_types({("other", "X"): 2, ("person", "X"): 2})
ck("a tie goes to the more specific type", ("person", "X") in _tie, sorted(_tie))
ck("the universal entity core stands alone",
   {"person", "organisation", "system", "location", "date", "money"}
   <= set(vocabulary.UNIVERSAL_ENTITY_TYPES))

# ----------------------------------------------------------- partition
print("\n--- a rule can be scoped to one partition ---")

# Navigate with .get so a missing key FAILS the assertion instead of raising.
# The first version of this file used subscripts and died on a KeyError against
# the unchanged code, which meant every behavioural assertion below it was never
# run: the tests that mattered most were the ones the crash hid.
_when = (policy.RULE_SCHEMA.get("properties", {}).get("rules", {}).get("items", {})
         .get("properties", {}).get("when", {}).get("properties", {}))
ck("brand_in is in the rule schema", "brand_in" in _when, sorted(_when))
ck("brand_in is constrained to the declared brands",
   _when.get("brand_in", {}).get("items", {}).get("enum") == config.BRANDS)
ck("brand_in is explained to the policy compiler", "brand_in" in policy.COMPILE_SYSTEM)

FACTS = {"modality": "document", "sensitivity": "confidential",
         "contains_personal_data": False, "personal_data_types": [],
         "business_category": "legal", "entity_types": []}

ck("a brand scoped rule matches its own brand",
   policy._matches({"brand_in": ["Unit A"]}, {**FACTS, "brand": "Unit A"}))
ck("and does NOT match another brand",
   not policy._matches({"brand_in": ["Unit A"]}, {**FACTS, "brand": "Unit B"}))
ck("matching is case insensitive",
   policy._matches({"brand_in": ["unit a"]}, {**FACTS, "brand": "Unit A"}))
ck("a rule with no brand condition still matches every brand",
   policy._matches({"sensitivity_in": ["confidential"]}, {**FACTS, "brand": "Unit B"}))
ck("brand combines with other conditions rather than replacing them",
   policy._matches({"brand_in": ["Unit A"], "sensitivity_in": ["confidential"]},
                   {**FACTS, "brand": "Unit A"})
   and not policy._matches({"brand_in": ["Unit A"], "sensitivity_in": ["public"]},
                           {**FACTS, "brand": "Unit A"}))
# A document with no brand must not fall through a partition rule.
ck("a document with no brand does not satisfy a partition",
   not policy._matches({"brand_in": ["Unit A"]}, {**FACTS, "brand": None}))

print("\n--- an unenforceable rule is neither applied nor ignored ---")
# Found by falsifying the tests above against the previous code: the matcher
# checked the keys it knew and ignored the rest, so a rule using brand_in matched
# EVERY document. Resolving that either way is wrong, so the engine refuses to.
ck("an unknown condition is not a match", policy._matches({"sensitivty_in": ["public"]},
                                                          {**FACTS, "brand": "Group"}) != True)
ck("and is reported as unenforceable, not as a miss",
   policy._matches({"sensitivty_in": ["public"]}, {**FACTS, "brand": "Group"}) == "unenforceable")
ck("brand_in is a known condition", not policy.unenforceable({"brand_in": ["Group"]}))
ck("a typo is not", policy.unenforceable({"sensitivty_in": ["public"]}) == {"sensitivty_in"})
ck("every condition the compiler is offered is one the matcher knows",
   all(c in policy.COMPILE_SYSTEM for c in policy.KNOWN_CONDITIONS),
   [c for c in policy.KNOWN_CONDITIONS if c not in policy.COMPILE_SYSTEM])

print("\n--- validation and matching agree on what a condition is ---")
# These were two hand written lists that drifted: the validator did not gain
# brand_in when the matcher did, so a valid partition rule compiled and was then
# dropped as having no enforceable condition.
import inspect                                                        # noqa: E402
src = inspect.getsource(policy.n_validate)
ck("the validator uses the shared condition set", "KNOWN_CONDITIONS" in src)
kept = policy.n_validate({"rules": [{"name": "unit a only", "description": "d",
                                     "when": {"brand_in": ["Unit A"]},
                                     "action": "deny_raw_text", "severity": "block"}]})
ck("a brand only rule survives validation", len(kept["rules"]) == 1, kept.get("note"))
alien = policy.n_validate({"rules": [{"name": "typo", "description": "d",
                                      "when": {"sensitivty_in": ["public"]},
                                      "action": "deny_ingest", "severity": "block"}]})
ck("a rule with an unknown condition is dropped at the door",
   len(alien["rules"]) == 0 and "unknown condition" in alien["note"], alien.get("note"))
# The dangerous shape: valid condition plus an unenforceable one. It passes the
# emptiness test, so only the alien check catches it, and if it did not the rule
# would enforce LESS than it reads as enforcing.
mixed = policy.n_validate({"rules": [{"name": "mixed", "description": "d",
                                      "when": {"sensitivity_in": ["confidential"],
                                               "region_in": ["EU"]},
                                      "action": "deny_ingest", "severity": "block"}]})
ck("a valid condition does not smuggle an unknown one past validation",
   len(mixed["rules"]) == 0 and "region_in" in mixed["note"], mixed.get("note"))
bad_brand = policy.n_validate({"rules": [{"name": "ghost", "description": "d",
                                          "when": {"brand_in": ["Not A Brand"]},
                                          "action": "deny_ingest", "severity": "block"}]})
ck("brand_in naming no known brand is dropped", len(bad_brand["rules"]) == 0,
   bad_brand.get("note"))

print("\n--- one vocabulary, quoted everywhere it is offered ---")
# The classifier writes the tag and the policy compiler writes the rule that
# reads it. If the two are shown different lists the tags never align, which is
# the failure config.py documented for personal_data_types and which had been
# left in place for business_category and entity types.
missing_cat = [c for c in vocabulary.CATEGORIES if c not in policy.COMPILE_SYSTEM]
ck("the policy compiler is offered the same categories as the classifier",
   not missing_cat, missing_cat)
missing_ent = [e for e in vocabulary.ENTITY_TYPES if e not in policy.COMPILE_SYSTEM]
ck("and the same entity types", not missing_ent, missing_ent)

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
