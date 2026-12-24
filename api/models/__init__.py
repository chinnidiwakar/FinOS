# Import all models here so Alembic's autogenerate sees the full metadata.
from api.models.audit import AuditEvent
from api.models.bill_digest import BillDigest
from api.models.connections import Connection
from api.models.counterparties import Counterparty
from api.models.holdings import Holding, HoldingFlow, HoldingValuation
from api.models.invites import AppSetting, DismissedDuplicatePair, InviteCode
from api.models.insurance import (
    HealthPolicyDetails,
    InsurancePolicy,
    LifePolicyDetails,
    PolicyDataSource,
    PolicyDocument,
    PolicyInsuredMember,
    PolicyPremium,
    PolicyVerificationEvent,
)
from api.models.mcp_oauth import McpOAuthClient, McpOAuthGrant
from api.models.persons import Person
from api.models.recurring import RecurringSeries
from api.models.sms_sender_rules import SmsSenderRule
from api.models.transactions import CategoryRule, Merchant, Transaction, TransactionSplit, TxnType

__all__ = [
    "AppSetting",
    "AuditEvent",
    "BillDigest",
    "CategoryRule",
    "Connection",
    "Counterparty",
    "DismissedDuplicatePair",
    "Holding",
    "HoldingFlow",
    "HoldingValuation",
    "HealthPolicyDetails",
    "InviteCode",
    "InsurancePolicy",
    "LifePolicyDetails",
    "McpOAuthClient",
    "McpOAuthGrant",
    "Merchant",
    "Person",
    "PolicyDataSource",
    "PolicyDocument",
    "PolicyInsuredMember",
    "PolicyPremium",
    "PolicyVerificationEvent",
    "RecurringSeries",
    "SmsSenderRule",
    "Transaction",
    "TransactionSplit",
    "TxnType",
]
