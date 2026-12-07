
import re
import unicodedata

from app.schemas.analysis_results import PartyValidationResult


# Legal entity suffixes that can be removed when
# checking for a possible name match.
LEGAL_SUFFIXES = [
    ("private", "limited"),
    ("pvt", "ltd"),
    ("pvt", "limited"),
    ("private", "ltd"),
    ("limited",),
    ("ltd",),
    ("incorporated",),
    ("inc",),
    ("corporation",),
    ("corp",),
    ("company",),
    ("co",),
    ("llc",),
    ("llp",),
    ("plc",),
    ("gmbh",),
]


def normalize_party_name(name: str) -> str:
    """
    Normalize a company name for conservative comparison.

    Handles:
    - Case differences
    - Unicode differences
    - Punctuation
    - Repeated whitespace

    Does not remove meaningful company-name words.
    """

    if not isinstance(name, str):
        return ""

    name = unicodedata.normalize("NFKC", name)

    name = name.casefold()

    # Replace punctuation and symbols with spaces.
    name = re.sub(r"[^\w\s]", " ", name)

    # Normalize whitespace.
    name = re.sub(r"\s+", " ", name)

    return name.strip()


def remove_legal_suffix(name: str) -> str:
    """
    Remove recognized legal suffixes from the end
    of a normalized company name.
    """

    tokens = name.split()

    changed = True

    while tokens and changed:
        changed = False

        for suffix in LEGAL_SUFFIXES:
            suffix_length = len(suffix)

            if len(tokens) < suffix_length:
                continue

            if tuple(tokens[-suffix_length:]) == suffix:
                tokens = tokens[:-suffix_length]
                changed = True
                break

    return " ".join(tokens)


def validate_represented_party(
    company_context: dict,
    contract_parties: list[dict],
) -> PartyValidationResult:
    """
    Compare the user's explicitly selected represented party
    against the parties extracted from the contract.

    Exact normalized matches are accepted.

    Legal-suffix-only matches require user confirmation.

    This service never silently chooses an unrelated party.
    """

    requested_name = company_context.get(
        "represented_party_name",
        ""
    )

    if not isinstance(requested_name, str) or not requested_name.strip():
        raise ValueError(
            "A valid represented_party_name is required."
        )

    if not isinstance(contract_parties, list):
        raise ValueError(
            "Contract parties must be provided as a list."
        )

    normalized_requested = normalize_party_name(
        requested_name
    )

    if not normalized_requested:
        raise ValueError(
            "The represented party name is invalid."
        )

    # --------------------------------------------------
    # 1. Find exact normalized matches
    # --------------------------------------------------

    exact_matches = []

    for index, party in enumerate(contract_parties):

        if not isinstance(party, dict):
            continue

        party_name = party.get("name")

        if not isinstance(party_name, str):
            continue

        normalized_party = normalize_party_name(
            party_name
        )

        if normalized_party == normalized_requested:
            exact_matches.append({
                "index": index,
                "name": party_name,
                "role": party.get("role", "")
            })

    if len(exact_matches) == 1:
        match = exact_matches[0]

        return PartyValidationResult(
            status="matched",
            requested_party_name=requested_name,
            matched_party_name=match["name"],
            matched_party_role=match["role"],
            matched_party_index=match["index"],
            requires_confirmation=False,
            message=(
                "The represented company matches a party "
                "identified in the contract."
            )
        )

    if len(exact_matches) > 1:
        return PartyValidationResult(
            status="ambiguous",
            requested_party_name=requested_name,
            requires_confirmation=True,
            message=(
                "Multiple contract parties have the same "
                "normalized name. User confirmation is required."
            )
        )

    # --------------------------------------------------
    # 2. Find possible matches after legal suffix removal
    # --------------------------------------------------

    requested_base = remove_legal_suffix(
        normalized_requested
    )

    possible_matches = []

    if requested_base:
        for index, party in enumerate(contract_parties):

            if not isinstance(party, dict):
                continue

            party_name = party.get("name")

            if not isinstance(party_name, str):
                continue

            normalized_party = normalize_party_name(
                party_name
            )

            party_base = remove_legal_suffix(
                normalized_party
            )

            if party_base and party_base == requested_base:
                possible_matches.append({
                    "index": index,
                    "name": party_name,
                    "role": party.get("role", "")
                })

    if len(possible_matches) == 1:
        match = possible_matches[0]

        return PartyValidationResult(
            status="possible_match",
            requested_party_name=requested_name,
            matched_party_name=match["name"],
            matched_party_role=match["role"],
            matched_party_index=match["index"],
            requires_confirmation=True,
            message=(
                "A possible party match was found after "
                "normalizing legal entity suffixes. "
                "User confirmation is required."
            )
        )

    if len(possible_matches) > 1:
        return PartyValidationResult(
            status="ambiguous",
            requested_party_name=requested_name,
            requires_confirmation=True,
            message=(
                "Multiple possible contract parties match "
                "the represented company name. "
                "User confirmation is required."
            )
        )

    # --------------------------------------------------
    # 3. No match
    # --------------------------------------------------

    return PartyValidationResult(
        status="not_found",
        requested_party_name=requested_name,
        requires_confirmation=True,
        message=(
            "The represented company could not be matched "
            "to any party identified in the contract."
        )
    )
