
import pytest

from app.services.party_validation_service import (
    normalize_party_name,
    remove_legal_suffix,
    validate_represented_party,
)


@pytest.fixture
def contract_parties():
    return [
        {
            "name": "ABC Technologies (Pvt) Ltd.",
            "role": "Customer",
            "description": "Customer party"
        },
        {
            "name": "GlobalTech Solutions (Pvt) Ltd.",
            "role": "Supplier",
            "description": "Supplier party"
        }
    ]


def test_normalize_party_name():
    result = normalize_party_name(
        "ABC Technologies (Pvt) Ltd."
    )

    assert result == "abc technologies pvt ltd"


def test_remove_legal_suffix():
    result = remove_legal_suffix(
        "abc technologies pvt ltd"
    )

    assert result == "abc technologies"


def test_exact_party_match(contract_parties):
    result = validate_represented_party(
        company_context={
            "represented_party_name": (
                "ABC Technologies (Pvt) Ltd."
            )
        },
        contract_parties=contract_parties
    )

    assert result.status == "matched"
    assert result.matched_party_name == (
        "ABC Technologies (Pvt) Ltd."
    )
    assert result.matched_party_role == "Customer"
    assert result.matched_party_index == 0
    assert result.requires_confirmation is False


def test_possible_match_with_missing_legal_suffix(
    contract_parties
):
    result = validate_represented_party(
        company_context={
            "represented_party_name": "ABC Technologies"
        },
        contract_parties=contract_parties
    )

    assert result.status == "possible_match"
    assert result.matched_party_role == "Customer"
    assert result.requires_confirmation is True


def test_party_not_found(contract_parties):
    result = validate_represented_party(
        company_context={
            "represented_party_name": (
                "Nimbus Software Solutions"
            )
        },
        contract_parties=contract_parties
    )

    assert result.status == "not_found"
    assert result.matched_party_name is None
    assert result.requires_confirmation is True


def test_ambiguous_exact_matches():
    parties = [
        {
            "name": "ABC Technologies Ltd",
            "role": "Customer"
        },
        {
            "name": "ABC Technologies Ltd",
            "role": "Supplier"
        }
    ]

    result = validate_represented_party(
        company_context={
            "represented_party_name": "ABC Technologies Ltd"
        },
        contract_parties=parties
    )

    assert result.status == "ambiguous"
    assert result.requires_confirmation is True


def test_ambiguous_possible_matches():
    parties = [
        {
            "name": "ABC Technologies Pvt Ltd",
            "role": "Customer"
        },
        {
            "name": "ABC Technologies Limited",
            "role": "Supplier"
        }
    ]

    result = validate_represented_party(
        company_context={
            "represented_party_name": "ABC Technologies"
        },
        contract_parties=parties
    )

    assert result.status == "ambiguous"
    assert result.requires_confirmation is True


def test_empty_represented_party_name():
    with pytest.raises(ValueError):
        validate_represented_party(
            company_context={
                "represented_party_name": ""
            },
            contract_parties=[]
        )
