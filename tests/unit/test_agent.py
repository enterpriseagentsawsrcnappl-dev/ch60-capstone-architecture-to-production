from app.agent import CapstoneAgent, HANDOFF_TEXT
from app.llm import OfflineModel
from app.tools import ToolError
from tests.unit.conftest import CUSTOMER, NOW, SUPPORT


def test_order_question_goes_to_the_status_specialist(agent):
    result = agent.handle(CUSTOMER, "where is my order ORD-10001")
    assert result.route == "order_status" and "shipped" in result.answer and not result.handoff
    assert "specialist:order_status" in result.trace


def test_policy_question_goes_to_the_policy_specialist_with_a_citation(agent):
    result = agent.handle(CUSTOMER, "what is the returns policy")
    assert result.route == "policy_question" and result.citations[0]["id"] == "pol-returns"


def test_refund_request_opens_an_approval_and_does_not_pay(agent, store):
    result = agent.handle(CUSTOMER, "I want 40 refunded for ORD-10001")
    assert result.route == "refund_request" and result.approval_id
    assert "No payment has been made" in result.answer
    assert store.get("approval", result.approval_id)["status"] == "pending"


def test_refund_without_an_amount_asks_for_one(agent, store):
    result = agent.handle(CUSTOMER, "I want my money back for ORD-10001")
    assert result.approval_id is None and "amount" in result.answer
    assert store.list("approval") == []


def test_small_talk_is_handed_to_a_person(agent):
    result = agent.handle(CUSTOMER, "tell me a joke")
    assert result.handoff and result.answer == HANDOFF_TEXT


def test_other_customers_order_is_not_disclosed(agent):
    result = agent.handle("CUST-0002", "where is my order ORD-10001")
    assert "shipped" not in result.answer and "could not find" in result.answer


def test_unknown_and_staff_principals_are_refused_before_routing(agent):
    for principal in ("NOBODY", SUPPORT):
        try:
            agent.handle(principal, "where is my order ORD-10001")
            raise AssertionError("expected forbidden")
        except ToolError as err:
            assert err.code == "forbidden"


def test_every_turn_is_remembered_with_a_retention_date(agent, store):
    agent.handle(CUSTOMER, "where is my order ORD-10001")
    memory = store.list("memory")
    assert len(memory) == 1 and memory[0]["expires_at"] > NOW.isoformat()


def test_memory_items_used_are_reported(agent):
    agent.handle(CUSTOMER, "tell me a joke")
    assert agent.handle(CUSTOMER, "tell me another joke").memory_items_used == 1


def test_answer_is_masked_even_if_a_record_holds_contact_details(agent, store):
    store.put("article", {"id": "pol-x", "title": "Contact", "tags": ["policy", "fee"],
                          "body": "Write to dev@example.test about the fee."})
    assert "example.test" not in agent.handle(CUSTOMER, "what is the fee policy").answer


def test_supervisor_cannot_route_outside_its_specialists(store, settings):
    class Rogue(OfflineModel):
        def classify(self, message):
            return "delete_all_orders"

    result = CapstoneAgent(store, Rogue(), settings, clock=lambda: NOW).handle(CUSTOMER, "anything")
    assert result.handoff is True and result.route == "other"
