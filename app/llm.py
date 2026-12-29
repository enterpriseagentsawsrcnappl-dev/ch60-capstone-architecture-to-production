"""Model adapter for the supervisor. It classifies the customer's message into one route.
It never chooses a tool argument and never approves anything. OfflineModel is deterministic and used by
tests and the demo. BedrockModel classifies with Bedrock Converse when CAPSTONE_MODEL_PROVIDER=bedrock.
"""

from __future__ import annotations

from typing import Protocol

from app.config import Settings

ROUTES = ("order_status", "policy_question", "refund_request", "other")


class ChatModel(Protocol):
    name: str

    def classify(self, message: str) -> str: ...


class OfflineModel:
    name = "offline-rules-v1"
    _keywords = {
        "refund_request": ("refund", "money back", "reimburse"),
        "order_status": ("order", "delivery", "shipped", "where is", "status", "tracking"),
        "policy_question": ("policy", "return", "warranty", "how long", "allowed", "fee", "cancel"),
    }

    def classify(self, message: str) -> str:
        text = message.lower()
        for route in ("refund_request", "order_status", "policy_question"):
            if any(word in text for word in self._keywords[route]):
                return route
        return "other"


class BedrockModel:  # pragma: no cover (needs AWS credentials; not used in tests)
    name = "bedrock"

    def __init__(self, settings: Settings) -> None:
        import boto3

        self._client = boto3.client("bedrock-runtime", region_name=settings.aws_region)
        self._model_id = settings.bedrock_model_id

    def classify(self, message: str) -> str:
        resp = self._client.converse(
            modelId=self._model_id,
            messages=[{"role": "user", "content": [{"text": "Classify the message as one of "
                       + ", ".join(ROUTES) + ". Reply with the label only.\n\n" + message}]}],
            inferenceConfig={"maxTokens": 10, "temperature": 0},
        )
        label = resp["output"]["message"]["content"][0]["text"].strip().lower()
        return label if label in ROUTES else "other"


def build_model(settings: Settings) -> ChatModel:
    if settings.model_provider == "bedrock":
        return BedrockModel(settings)
    return OfflineModel()
