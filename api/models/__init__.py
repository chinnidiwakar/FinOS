# Import all models here so Alembic's autogenerate sees the full metadata.
from api.models.audit import AuditEvent
from api.models.bill_digest import BillDigest
from api.models.connections import Connection
from api.models.counterparties import Counterparty
from api.models.holdings import Holding, HoldingFlow, HoldingValuation
from api.models.invites import AppSetting, DismissedDuplicatePair, InviteCode
from api.models.planning import (
    Budget,
    Goal,
    GoalPledge,
    MonthlySnapshot,
    ReportPreset,
    Tag,
    TransactionAttachment,
    TransactionTag,
)
from api.models.sure_advanced import Loan, RetirementPlan, UserMfa, WebPushSubscription
from api.models.tracking import ExchangeRate, Insight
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
from api.models.transactions import CategoryRule, Merchant, Transaction, TransactionSplit, TxnType, UserCategory

__all__ = [
    "AppSetting",
    "AuditEvent",
    "BillDigest",
    "Budget",
    "CategoryRule",
    "Connection",
    "Counterparty",
    "DismissedDuplicatePair",
    "Goal",
    "GoalPledge",
    "Holding",
    "HoldingFlow",
    "ExchangeRate",
    "HoldingValuation",
    "HealthPolicyDetails",
    "Insight",
    "InviteCode",
    "InsurancePolicy",
    "LifePolicyDetails",
    "Loan",
    "McpOAuthClient",
    "McpOAuthGrant",
    "Merchant",
    "MonthlySnapshot",
    "ReportPreset",
    "Person",
    "PolicyDataSource",
    "PolicyDocument",
    "PolicyInsuredMember",
    "PolicyPremium",
    "PolicyVerificationEvent",
    "RecurringSeries",
    "RetirementPlan",
    "SmsSenderRule",
    "Tag",
    "Transaction",
    "TransactionAttachment",
    "TransactionSplit",
    "TransactionTag",
    "TxnType",
    "UserCategory",
    "UserMfa",
    "WebPushSubscription",
]
