from datetime import date, datetime, timezone

import pytest
from pydantic import ValidationError

from app.prompts.lifecycle import LIFECYCLE_SYSTEM_PROMPT
from app.schemas.lifecycle import LifecycleDateFact, LifecycleRecordResponse
from app.services.lifecycle_service import serialize_lifecycle_document


def test_stored_record_is_accepted_by_the_api_response():
    """The response forbids unknown keys, so internal ones must go."""

    now = datetime.now(timezone.utc)

    record = serialize_lifecycle_document({
        "_id": "mongo-id",
        "lifecycle_record_id": "record-1",
        "contract_id": "contract-1",
        "analysis_id": "analysis-1",
        "extraction_id": "extraction-1",
        "user_id": "user-1",
        "record_type": "initial_term",
        "title": "Initial term",
        "data": {"value": 12},
        "evidence_verification": {"status": "verified"},
        "fingerprint": "abc",
        "created_at": now,
        "updated_at": now,
    })

    assert "user_id" not in record
    assert LifecycleRecordResponse(**record).title == "Initial term"


def date_fact(value):
    return LifecycleDateFact(
        date_type="explicit",
        date_value=value,
        source_quote="takes effect on 1 January 2027",
        source_location="page_4",
    )


@pytest.mark.parametrize("value", [
    "2027-01-01",
    "1 January 2027",
    "1st January 2027",
    "January 1, 2027",
    "1 Jan 2027",
])
def test_written_dates_are_accepted(value):
    assert date_fact(value).date_value == date(2027, 1, 1)


@pytest.mark.parametrize("value", ["01/02/2027", "31 February 2027", "soon"])
def test_ambiguous_or_impossible_dates_are_rejected(value):
    with pytest.raises(ValidationError):
        date_fact(value)


def test_prompt_tells_the_ai_the_date_format():
    # The schema sent to the AI has its date format stripped.
    assert "YYYY-MM-DD" in LIFECYCLE_SYSTEM_PROMPT


# ------------------------------------------------------------------
# Regression fixture: clauses from the Managed IT Services and
# Support Agreement used to validate lifecycle extraction.
# ------------------------------------------------------------------

from types import SimpleNamespace

from app.schemas.lifecycle import RenewalTerms, TerminationRight
from app.services import lifecycle_service as service

CLAUSE_5_5 = (
    "With effect from the start of any Renewal Term the Provider may "
    "increase the Monthly Service Fee and hourly rates by not more than "
    "5%, by giving the Customer at least 60 days\u2019 written notice "
    "before the expiry of the then-current term."
)
CLAUSE_14_4 = (
    "This Agreement renews automatically in accordance with clause 18. "
    "A party may prevent renewal by giving the other party at least "
    "30 days\u2019 written notice before expiry."
)
CLAUSE_15_2 = (
    "Either party may terminate this Agreement by written notice to the "
    "other if the other party commits a material breach of this Agreement "
    "and the breach is not remedied within 30 days after written notice "
    "requiring it to be remedied."
)
CLAUSE_18_2 = (
    "Either party must provide 90 days\u2019 written notice before expiry "
    "to prevent automatic renewal of this Agreement."
)
CLAUSE_18_3 = (
    "Unless notice has been given in accordance with clause 18.2, this "
    "Agreement renews automatically at the end of the Initial Term and of "
    "each subsequent renewal period for successive periods of 12 months "
    "(each a Renewal Term) on the terms then in force, as adjusted under "
    "clause 5.5."
)

CHUNKS = [
    {"chunk_index": 0, "source_location": "page_1", "page_number": 1,
     "text": "Effective Date\n1 January 2027"},
    {"chunk_index": 5, "source_location": "page_6", "page_number": 6,
     "text": "5.5 Price adjustment. The Charges are fixed. " + CLAUSE_5_5},
    {"chunk_index": 9, "source_location": "page_10", "page_number": 10,
     "text": "14.4 Renewal administration. " + CLAUSE_14_4
     + " 15.2 Material breach. " + CLAUSE_15_2},
    {"chunk_index": 10, "source_location": "page_11", "page_number": 11,
     "text": "18.2 " + CLAUSE_18_2 + " 18.3 " + CLAUSE_18_3},
]


def renewal(quote, location, **values):
    return RenewalTerms(
        source_quote=quote,
        source_location=location,
        provision_category=values.pop("provision_category", "renewal"),
        renewal_type=values.pop("renewal_type", "automatic"),
        **values,
    ).model_dump(mode="json")


def flatten(**result):
    empty = {
        "effective_dates": [], "commencement_dates": [],
        "initial_terms": [], "expiry_dates": [],
        "renewal_terms": [], "termination_rights": [],
        "extension_options": [],
    }
    return service.flatten_lifecycle_results(
        [{"batch_index": 0, "result": {**empty, **result}}]
    )


async def verify(records):
    return await service.verify_lifecycle_records(records, CHUNKS)


def statuses(record):
    return {
        item["field_name"]: item["verification_status"]
        for item in record["field_evidence"]
    }


def test_both_renewal_notice_periods_are_kept_from_one_batch():
    records = flatten(renewal_terms=[
        renewal(CLAUSE_14_4, "page_10",
                provision_category="renewal_notice",
                renewal_notice_period="30 days",
                notice_method="written notice"),
        renewal(CLAUSE_18_2, "page_11",
                provision_category="renewal_notice",
                renewal_notice_period="90 days",
                notice_method="written notice"),
    ])

    periods = [r["data"]["renewal_notice_period"] for r in records]
    assert periods == ["30 days", "90 days"]
    assert [r["title"] for r in records] == ["Renewal notice"] * 2


def test_price_increase_notice_is_not_a_renewal():
    records = flatten(renewal_terms=[
        renewal(CLAUSE_5_5, "page_6", renewal_type="not_specified",
                renewal_notice_period="60 days"),
        renewal(CLAUSE_18_3, "page_11", renewal_period="12 months"),
    ])

    assert [r["data"]["source_quote"] for r in records] == [CLAUSE_18_3]


def test_written_notice_is_a_method_not_a_period():
    right = TerminationRight(
        source_quote=CLAUSE_15_2,
        source_location="page_10",
        responsible_party="Either party",
        termination_type="for_breach",
        notice_period="written notice",
        cure_period="30 days",
    )

    assert right.notice_period is None
    assert right.notice_method == "written notice"
    assert right.cure_period == "30 days"


@pytest.mark.anyio
async def test_value_missing_from_its_quote_is_unsupported():
    # The 90 days is in clause 18.2, not in the 18.3 quote given.
    [record] = await verify(flatten(renewal_terms=[
        renewal(CLAUSE_18_3, "page_11",
                renewal_period="12 months",
                renewal_notice_period="90 days"),
    ]))

    assert statuses(record) == {
        "renewal_period": "verified",
        "renewal_notice_period": "unsupported_value",
    }
    assert record["fields_verified"] is False


@pytest.mark.anyio
async def test_value_with_its_own_field_evidence_is_verified():
    data = renewal(CLAUSE_18_3, "page_11",
                   renewal_period="12 months",
                   renewal_notice_period="90 days")
    data["field_evidence"] = [{
        "field_name": "renewal_notice_period",
        "extracted_value": "90 days",
        "source_quote": CLAUSE_18_2,
        "source_location": "page_11",
    }]

    [record] = await verify(flatten(renewal_terms=[data]))

    assert record["fields_verified"] is True
    notice = next(
        item for item in record["field_evidence"]
        if item["field_name"] == "renewal_notice_period"
    )
    assert notice["source_quote"] == CLAUSE_18_2
    # Only checked entries are kept; the AI's raw list is removed.
    assert "field_evidence" not in record["data"]


@pytest.mark.anyio
async def test_field_quote_that_is_not_in_the_contract_is_not_found():
    data = renewal(CLAUSE_18_3, "page_11", renewal_notice_period="45 days")
    data["field_evidence"] = [{
        "field_name": "renewal_notice_period",
        "extracted_value": "45 days",
        "source_quote": "Either party must provide 45 days notice.",
        "source_location": "page_11",
    }]

    [record] = await verify(flatten(renewal_terms=[data]))

    assert statuses(record)["renewal_notice_period"] in (
        "not_found", "unsupported_value"
    )
    assert record["fields_verified"] is False


@pytest.mark.anyio
async def test_effective_date_is_checked_against_the_written_date():
    [record] = await verify(flatten(effective_dates=[{
        "source_quote": "Effective Date\n1 January 2027",
        "source_location": "page_1",
        "date_type": "explicit",
        "date_value": "2027-01-01",
        "date_expression": None,
        "field_evidence": [],
    }]))

    assert statuses(record) == {"date_value": "verified"}


@pytest.mark.parametrize("value, quote, expected", [
    ("90 days", CLAUSE_18_2, True),
    ("30 days", CLAUSE_18_2, False),
    ("14-day", "after a 14-day cure period has elapsed", True),
    ("thirty days", "within thirty (30) days of receipt", True),
    ("written notice", CLAUSE_18_2, True),
    ("registered post", CLAUSE_18_2, False),
    ("immediate", "with immediate effect by written notice", True),
])
def test_value_is_supported(value, quote, expected):
    assert service.value_is_supported("x", value, quote) is expected


@pytest.mark.anyio
async def test_manual_extraction_updates_the_analysis_summary(monkeypatch):
    analysis = {
        "analysis_id": "analysis-1", "contract_id": "contract-1",
        "user_id": "user-1", "extraction_id": "extraction-1",
        "status": "completed",
        "result": {"lifecycle_summary": {"total_records": 11,
                                         "total_batches": 6}},
    }
    updates = []
    stored = {}

    class Collection:
        async def find_one(self, query):
            return dict(analysis) if query.get("analysis_id") else None

        async def update_one(self, query, update, upsert=False):
            updates.append((query, update))
            if "fingerprint" in query:
                stored[query["fingerprint"]] = update

        async def delete_many(self, query):
            return None

    db = SimpleNamespace(analyses=Collection(),
                         contract_lifecycle=Collection())
    monkeypatch.setattr(service, "get_database", lambda: db)

    async def prepared(**kwargs):
        return {"extraction_id": "extraction-1", "batches": []}

    async def batches(**kwargs):
        same = renewal(CLAUSE_18_3, "page_11", renewal_period="12 months")
        # The same provision found in two batches.
        return [
            {"batch_index": 0, "result": {"renewal_terms": [same]}},
            {"batch_index": 1, "result": {"renewal_terms": [same]}},
        ]

    async def chunks(**kwargs):
        return CHUNKS

    monkeypatch.setattr(service, "prepare_contract_batches", prepared)
    monkeypatch.setattr(service, "extract_lifecycle_batches", batches)
    monkeypatch.setattr(service, "load_lifecycle_chunks", chunks)

    result = await service.extract_and_store_contract_lifecycle(
        contract_id="contract-1",
        analysis_id="analysis-1",
        user_id="user-1",
    )

    assert result["total_records"] == len(stored) == 1

    query, update = updates[-1]
    assert query["status"] == "completed"
    assert update["$set"]["result.lifecycle_summary"] == {
        "total_records": 1,
        "total_batches": 2,
    }


# ---------- Several dates and terms from one batch ----------

from app.schemas.lifecycle import ContractLifecycleExtractionResult

CLAUSE_2_1 = "The Initial Term of this Agreement is 12 months."
CLAUSE_18_1 = "The Initial Term for Managed Services is 24 months."


def ai_date(quote, value):
    return {
        "source_quote": quote,
        "source_location": "page_4",
        "date_type": "explicit",
        "date_value": value,
        "field_evidence": [],
    }


def ai_term(quote, expression, months):
    return {
        "source_quote": quote,
        "source_location": "page_4",
        "duration_expression": expression,
        "duration_months": months,
        "field_evidence": [],
    }


def one_batch(**fields):
    """Validate as the AI response would be, then flatten it."""

    result = ContractLifecycleExtractionResult.model_validate(fields)
    return service.flatten_lifecycle_results([
        {"batch_index": 0, "result": result.model_dump(mode="json")}
    ])


def test_two_initial_terms_from_one_batch_are_both_kept():
    records = one_batch(initial_terms=[
        ai_term(CLAUSE_2_1, "12 months", 12),
        ai_term(CLAUSE_18_1, "24 months", 24),
    ])

    assert [r["record_type"] for r in records] == ["initial_term"] * 2
    assert [r["title"] for r in records] == ["Initial term"] * 2
    assert [r["data"]["duration_months"] for r in records] == [12, 24]


def test_every_date_list_becomes_separate_records():
    records = one_batch(
        effective_dates=[
            ai_date("takes effect on 1 January 2027", "2027-01-01"),
            ai_date("Schedule 2 takes effect on 1 March 2027", "2027-03-01"),
        ],
        commencement_dates=[
            ai_date("Services commence on 15 January 2027", "2027-01-15"),
            ai_date("Support commences on 1 February 2027", "2027-02-01"),
        ],
        expiry_dates=[
            ai_date("This Agreement expires on 31 December 2027",
                    "2027-12-31"),
            ai_date("Schedule 2 expires on 28 February 2029", "2029-02-28"),
        ],
    )

    by_type = {}
    for record in records:
        by_type.setdefault(record["record_type"], []).append(
            record["data"]["date_value"]
        )

    assert by_type == {
        "effective_date": ["2027-01-01", "2027-03-01"],
        "commencement_date": ["2027-01-15", "2027-02-01"],
        "expiry_date": ["2027-12-31", "2029-02-28"],
    }


def test_empty_lists_produce_no_records():
    assert one_batch() == []


def test_old_single_date_field_is_rejected():
    """The schema only accepts the list fields, so the AI can't send one."""

    with pytest.raises(ValidationError):
        ContractLifecycleExtractionResult.model_validate({
            "effective_date": ai_date(
                "takes effect on 1 January 2027", "2027-01-01"
            ),
        })


@pytest.mark.anyio
async def test_each_initial_term_is_checked_against_its_own_quote():
    chunks = [{
        "chunk_index": 3, "source_location": "page_4", "page_number": 4,
        "text": CLAUSE_2_1 + " " + CLAUSE_18_1,
    }]
    records = one_batch(initial_terms=[
        ai_term(CLAUSE_2_1, "12 months", 12),
        ai_term(CLAUSE_2_1, "24 months", 24),
    ])

    verified = await service.verify_lifecycle_records(records, chunks)

    assert [statuses(r) for r in verified] == [
        {"duration_expression": "verified"},
        {"duration_expression": "unsupported_value"},
    ]
    assert [r["fields_verified"] for r in verified] == [True, False]


# ---------- Termination timing ----------

CLAUSE_15_3 = (
    "Either party may terminate this Agreement with immediate effect by "
    "written notice if the other party becomes insolvent."
)


def termination(**values):
    return {
        "source_quote": CLAUSE_15_3,
        "source_location": "page_10",
        "responsible_party": "Either party",
        "field_evidence": [],
        **values,
    }


def test_insolvency_keeps_its_type_and_timing_apart():
    right = TerminationRight.model_validate(termination(
        termination_type="for_insolvency",
        termination_timing="immediate",
        notice_method="written notice",
    ))

    assert right.termination_type == "for_insolvency"
    assert right.termination_timing == "immediate"
    assert right.notice_period is None


def test_timing_defaults_to_not_specified():
    right = TerminationRight.model_validate(
        termination(termination_type="for_breach")
    )

    assert right.termination_timing == "not_specified"


@pytest.mark.parametrize("legacy", [
    "immediate", "after_notice", "after_cure_period",
])
def test_legacy_timing_type_is_still_accepted(legacy):
    right = TerminationRight.model_validate(
        termination(termination_type=legacy)
    )

    assert right.termination_type == legacy
    assert right.termination_timing == legacy


def test_legacy_type_does_not_overwrite_a_stated_timing():
    right = TerminationRight.model_validate(termination(
        termination_type="immediate",
        termination_timing="after_notice",
    ))

    assert right.termination_timing == "after_notice"


def test_unknown_timing_is_rejected():
    with pytest.raises(ValidationError):
        TerminationRight.model_validate(termination(
            termination_type="for_insolvency",
            termination_timing="soon",
        ))


def test_prompt_no_longer_offers_timings_as_types():
    from app.prompts.lifecycle import LIFECYCLE_SYSTEM_PROMPT as prompt

    types = prompt.split("right arises:")[1].split("Never use")[0]
    assert "immediate" not in types
    assert "termination_timing" in prompt
    assert '"for_insolvency"' in prompt


@pytest.mark.anyio
async def test_immediate_timing_is_checked_against_the_quote():
    chunks = [{
        "chunk_index": 9, "source_location": "page_10", "page_number": 10,
        "text": "15.3 " + CLAUSE_15_3 + " 15.4 " + CLAUSE_15_2,
    }]
    records = one_batch(termination_rights=[
        termination(termination_type="for_insolvency",
                    termination_timing="immediate",
                    notice_method="written notice"),
        {**termination(termination_type="for_breach",
                       termination_timing="immediate"),
         "source_quote": CLAUSE_15_2},
    ])

    verified = await service.verify_lifecycle_records(records, chunks)

    assert statuses(verified[0]) == {
        "notice_method": "verified",
        "termination_timing": "verified",
    }
    assert statuses(verified[1])["termination_timing"] == "unsupported_value"
    assert [r["fields_verified"] for r in verified] == [True, False]


@pytest.mark.anyio
async def test_not_specified_timing_is_not_checked():
    chunks = [{
        "chunk_index": 9, "source_location": "page_10", "page_number": 10,
        "text": CLAUSE_15_3,
    }]
    [record] = await service.verify_lifecycle_records(
        one_batch(termination_rights=[termination(
            termination_type="for_insolvency",
        )]),
        chunks,
    )

    assert "termination_timing" not in statuses(record)


# ---------- Review fixes: timing checks ----------

CLAUSE_CONVENIENCE = (
    "Either party may terminate this Agreement for convenience on 90 "
    "days\u2019 written notice and must immediately return all "
    "Confidential Information."
)


@pytest.mark.parametrize("timing, quote, expected", [
    ("immediate", CLAUSE_15_3, True),
    ("immediate", "The Customer may terminate this Agreement immediately "
                  "if the Provider is convicted of fraud.", True),
    ("immediate", "The Provider may immediately terminate the Services.",
     True),
    ("immediate", "The Customer may terminate forthwith.", True),
    # "immediately" is about returning data, not about termination.
    ("immediate", CLAUSE_CONVENIENCE, False),
    ("immediate", CLAUSE_15_2, False),
    ("after_notice", CLAUSE_CONVENIENCE, True),
    ("after_notice", "by giving notice of not less than thirty (30) days",
     True),
    # Written notice with no period does not establish a notice period.
    ("after_notice", CLAUSE_15_3, False),
    ("after_cure_period", CLAUSE_15_2, True),
    ("after_cure_period", "after a 14-day cure period has elapsed", True),
    ("after_cure_period", CLAUSE_CONVENIENCE, False),
    ("not_specified", CLAUSE_15_2, False),
])
def test_timing_must_be_stated_by_the_quote(timing, quote, expected):
    assert service.value_is_supported(
        "termination_timing", timing, quote
    ) is expected


@pytest.mark.anyio
async def test_timing_is_not_verified_by_an_extracted_period_alone():
    """The record has a 90-day notice period, but the timing claims a
    cure period that the quote never mentions."""

    chunks = [{
        "chunk_index": 9, "source_location": "page_10", "page_number": 10,
        "text": CLAUSE_CONVENIENCE,
    }]
    [record] = await service.verify_lifecycle_records(
        one_batch(termination_rights=[{
            **termination(
                termination_type="for_convenience",
                termination_timing="after_cure_period",
                notice_period="90 days",
            ),
            "source_quote": CLAUSE_CONVENIENCE,
        }]),
        chunks,
    )

    assert statuses(record) == {
        "notice_period": "verified",
        "termination_timing": "unsupported_value",
    }
    assert record["fields_verified"] is False


# ---------- Review fixes: price adjustment filter ----------

@pytest.mark.parametrize("quote", [
    CLAUSE_5_5,
    "The Provider may increase its service fee upon renewal.",
    "The Provider may increase the Charges by giving 60 days\u2019 notice "
    "before the Agreement renews.",
    "The Monthly Service Fee will be increased by 3% on each Renewal Term.",
    "Rates are adjusted annually in line with CPI at renewal.",
])
def test_price_clauses_that_mention_renewal_are_dropped(quote):
    assert service.is_price_adjustment(quote) is True


@pytest.mark.parametrize("quote", [
    CLAUSE_14_4,
    CLAUSE_18_2,
    CLAUSE_18_3,
    # States how the contract renews, so it is kept despite the price part.
    "This Agreement renews automatically for successive 12 month periods "
    "at the Provider\u2019s then-current rates, as adjusted under clause 5.5.",
])
def test_renewal_clauses_are_kept(quote):
    assert service.is_price_adjustment(quote) is False


def test_price_clause_is_dropped_even_when_categorised_as_renewal_notice():
    records = flatten(renewal_terms=[
        renewal("The Provider may increase its service fee upon renewal "
                "by giving 60 days\u2019 written notice.", "page_6",
                provision_category="renewal_notice",
                renewal_notice_period="60 days"),
    ])

    assert records == []


# ---------- Review fixes: persistence ----------

class FakeLifecycle:
    """In-memory stand-in for db.contract_lifecycle and db.analyses."""

    def __init__(self, analysis):
        self.analysis = analysis
        self.docs = {}
        self.fail_on_write = False

    def _matches(self, doc, query):
        for key, value in query.items():
            if isinstance(value, dict) and "$nin" in value:
                if doc.get(key) in value["$nin"]:
                    return False
            elif doc.get(key) != value:
                return False
        return True

    async def find_one(self, query):
        for doc in self.docs.values():
            if self._matches(doc, query):
                return dict(doc)
        return None

    async def update_one(self, query, update, upsert=False):
        if self.fail_on_write:
            raise RuntimeError("database unavailable")
        key = query["fingerprint"]
        doc = self.docs.get(key)
        if doc is None:
            doc = {**query, **update.get("$setOnInsert", {})}
        doc.update(update["$set"])
        self.docs[key] = doc

    async def delete_many(self, query):
        for key in [k for k, d in self.docs.items()
                    if self._matches(d, query)]:
            del self.docs[key]


class FakeAnalyses:
    def __init__(self, analysis):
        self.analysis = analysis

    async def find_one(self, query):
        return dict(self.analysis)

    async def update_one(self, query, update):
        for key, value in update["$set"].items():
            if key == "result.lifecycle_summary":
                self.analysis["result"]["lifecycle_summary"] = value


@pytest.fixture
def lifecycle_db(monkeypatch):
    analysis = {
        "analysis_id": "analysis-1", "contract_id": "contract-1",
        "user_id": "user-1", "extraction_id": "extraction-1",
        "status": "completed",
        "result": {"lifecycle_summary": {"total_records": 0,
                                         "total_batches": 0}},
    }
    db = SimpleNamespace(
        analyses=FakeAnalyses(analysis),
        contract_lifecycle=FakeLifecycle(analysis),
    )
    state = {"batches": []}

    async def prepared(**kwargs):
        return {"extraction_id": "extraction-1", "batches": []}

    async def batches(**kwargs):
        if isinstance(state["batches"], Exception):
            raise state["batches"]
        return state["batches"]

    async def chunks(**kwargs):
        return CHUNKS

    monkeypatch.setattr(service, "get_database", lambda: db)
    monkeypatch.setattr(service, "prepare_contract_batches", prepared)
    monkeypatch.setattr(service, "extract_lifecycle_batches", batches)
    monkeypatch.setattr(service, "load_lifecycle_chunks", chunks)

    async def run(batch_results):
        state["batches"] = batch_results
        return await service.extract_and_store_contract_lifecycle(
            contract_id="contract-1",
            analysis_id="analysis-1",
            user_id="user-1",
        )

    return SimpleNamespace(
        run=run,
        stored=db.contract_lifecycle.docs,
        collection=db.contract_lifecycle,
        summary=lambda: analysis["result"]["lifecycle_summary"],
    )


NOTICE_30 = renewal(CLAUSE_14_4, "page_10",
                    provision_category="renewal_notice",
                    renewal_notice_period="30 days")
NOTICE_90 = renewal(CLAUSE_18_2, "page_11",
                    provision_category="renewal_notice",
                    renewal_notice_period="90 days")
RENEWAL_12 = renewal(CLAUSE_18_3, "page_11", renewal_period="12 months")


def batch(index, *renewals):
    return {"batch_index": index,
            "result": {"renewal_terms": list(renewals)}}


@pytest.mark.anyio
async def test_same_provision_in_two_batches_is_stored_once(lifecycle_db):
    result = await lifecycle_db.run([batch(0, RENEWAL_12),
                                     batch(1, RENEWAL_12)])

    assert result["total_extracted"] == 2
    assert result["total_records"] == len(lifecycle_db.stored) == 1
    assert lifecycle_db.summary() == {"total_records": 1,
                                      "total_batches": 2}


@pytest.mark.anyio
async def test_running_the_same_extraction_again_adds_nothing(lifecycle_db):
    batches = [batch(0, NOTICE_30, NOTICE_90), batch(1, RENEWAL_12)]

    first = await lifecycle_db.run(batches)
    first_ids = {d["lifecycle_record_id"]: d["created_at"]
                 for d in lifecycle_db.stored.values()}
    second = await lifecycle_db.run(batches)

    assert first["total_records"] == second["total_records"] == 3
    assert len(lifecycle_db.stored) == 3
    # Same records, same IDs and creation times.
    assert {d["lifecycle_record_id"]: d["created_at"]
            for d in lifecycle_db.stored.values()} == first_ids


@pytest.mark.anyio
async def test_fewer_records_remove_the_obsolete_ones(lifecycle_db):
    await lifecycle_db.run([batch(0, NOTICE_30, NOTICE_90, RENEWAL_12)])
    result = await lifecycle_db.run([batch(0, NOTICE_90)])

    periods = [d["data"]["renewal_notice_period"]
               for d in lifecycle_db.stored.values()]
    assert result["total_records"] == 1
    assert periods == ["90 days"]
    assert lifecycle_db.summary()["total_records"] == 1


@pytest.mark.anyio
async def test_failed_extraction_leaves_existing_records(lifecycle_db):
    await lifecycle_db.run([batch(0, NOTICE_30, NOTICE_90)])
    before = {k: dict(v) for k, v in lifecycle_db.stored.items()}

    with pytest.raises(service.LifecycleBatchAnalysisError):
        await lifecycle_db.run(service.LifecycleBatchAnalysisError([
            {"batch_index": 3, "error_type": "AIError",
             "error": "rate limited"},
        ]))

    assert lifecycle_db.stored == before
    assert lifecycle_db.summary()["total_records"] == 2


@pytest.mark.anyio
async def test_unverifiable_record_aborts_before_anything_changes(
    lifecycle_db,
):
    await lifecycle_db.run([batch(0, NOTICE_30)])
    before = {k: dict(v) for k, v in lifecycle_db.stored.items()}
    missing_quote = {**NOTICE_90, "source_quote": ""}

    with pytest.raises(service.LifecycleExtractionError):
        await lifecycle_db.run([batch(0, NOTICE_90, missing_quote)])

    assert lifecycle_db.stored == before


@pytest.mark.anyio
async def test_zero_records_clear_old_ones_and_the_summary(lifecycle_db):
    await lifecycle_db.run([batch(0, NOTICE_30, NOTICE_90)])
    result = await lifecycle_db.run([batch(0), batch(1)])

    assert result["total_records"] == 0
    assert lifecycle_db.stored == {}
    assert lifecycle_db.summary() == {"total_records": 0,
                                      "total_batches": 2}


@pytest.mark.anyio
async def test_two_initial_terms_in_one_batch_are_both_stored(lifecycle_db):
    terms = {"batch_index": 0, "result": {"initial_terms": [
        ai_term("The Initial Term is 12 months.", "12 months", 12),
        ai_term("The Initial Term for Managed Services is 24 months.",
                "24 months", 24),
    ]}}

    result = await lifecycle_db.run([terms])

    months = sorted(d["data"]["duration_months"]
                    for d in lifecycle_db.stored.values())
    assert result["total_records"] == 2
    assert months == [12, 24]
