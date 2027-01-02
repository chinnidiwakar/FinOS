import re
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator


VALID_PATTERN_TYPES = {"contains", "exact", "regex"}

# Structured rule-condition vocabulary (shared with services/rules_engine.py)
RULE_FIELDS = {
    "text", "description", "merchant_clean", "amount", "txn_type", "account_id",
    "tag", "notes", "category", "user_category", "source", "direction", "nature",
    "txn_date", "is_pending", "confidence",
}
RULE_OPERATORS = {
    "contains", "not_contains", "exact", "regex", "starts_with", "ends_with",
    "eq", "neq", "gt", "gte", "lt", "lte", "between", "in", "is_null", "is_empty",
}
RULE_ACTIONS = {
    "set_category", "set_merchant", "set_notes", "append_notes",
    "set_tags", "add_tags", "remove_tags", "mark_transfer", "split",
    "ai_categorize",
}
TRANSFER_KINDS = {"transfer", "cc_payment", "loan_payment", "investment"}

STANDARD_CATEGORIES = [
    "Food & Dining",
    "Groceries",
    "Transport",
    "Fuel",
    "Shopping",
    "Entertainment",
    "Health",
    "Utilities",
    "Rent",
    "Rent Received",
    "Salary",
    "Honorarium / Consulting",
    "Business / Side Income",
    "Interest Income",
    "Dividend Income",
    "Investments",
    "Transfer",
    "EMI",
    "Insurance",
    "Education",
    "Travel",
    "Banking Fees",
    "Credit Card Payment",
    "Cashback",
    "Refund",
    "Subscription",
    "Lending",
    "Other",
]


class RuleCondition(BaseModel):
    field: str
    operator: str = "contains"
    value: Any = None

    @field_validator("field")
    @classmethod
    def _validate_field(cls, v: str) -> str:
        if v not in RULE_FIELDS:
            raise ValueError(f"field must be one of {sorted(RULE_FIELDS)}")
        return v

    @field_validator("operator")
    @classmethod
    def _validate_operator(cls, v: str) -> str:
        if v not in RULE_OPERATORS:
            raise ValueError(f"operator must be one of {sorted(RULE_OPERATORS)}")
        return v

    @model_validator(mode="after")
    def _validate_regex(self) -> "RuleCondition":
        if self.operator == "regex":
            val = self.value
            if isinstance(val, str) and val:
                try:
                    re.compile(val)
                except re.error as e:
                    raise ValueError(f"Invalid regex pattern: {e}")
        return self


class RuleConditionGroup(BaseModel):
    op: Literal["and", "or"] = "and"
    children: list["RuleCondition | RuleConditionGroup"] = Field(default_factory=list)


RuleConditionGroup.model_rebuild()


class SplitAllocation(BaseModel):
    category: str
    amount: Decimal | None = None
    pct: float | None = None
    subcategory: str | None = None
    notes: str | None = None


class RuleAction(BaseModel):
    type: str
    category: str | None = None
    subcategory: str | None = None
    merchant: str | None = None
    notes: str | None = None
    tags: list[str] = Field(default_factory=list)
    tag_ids: list[UUID] = Field(default_factory=list)
    kind: str | None = None
    allocations: list[SplitAllocation] = Field(default_factory=list)

    @field_validator("type")
    @classmethod
    def _validate_type(cls, v: str) -> str:
        if v not in RULE_ACTIONS:
            raise ValueError(f"action type must be one of {sorted(RULE_ACTIONS)}")
        return v

    @model_validator(mode="after")
    def _validate_action(self) -> "RuleAction":
        if self.type == "set_category" and not self.category:
            raise ValueError("set_category requires a category")
        if self.type == "set_merchant" and not self.merchant:
            raise ValueError("set_merchant requires a merchant")
        if self.type in {"set_notes", "append_notes"} and self.notes is None:
            raise ValueError("notes action requires notes")
        if self.type in {"set_tags", "add_tags", "remove_tags"} and not (self.tags or self.tag_ids):
            raise ValueError("tag action requires tags or tag_ids")
        if self.type == "mark_transfer" and (self.kind or "transfer") not in TRANSFER_KINDS:
            raise ValueError(f"kind must be one of {sorted(TRANSFER_KINDS)}")
        if self.type == "split":
            if len(self.allocations) < 2:
                raise ValueError("split action requires at least 2 allocations")
        return self


class CategoryRuleRead(BaseModel):
    model_config = {"from_attributes": True}
    id: UUID
    person_id: UUID | None
    source: str  # 'seed' | 'user' | 'learned'
    pattern: str
    pattern_type: str
    merchant_clean: str | None
    category: str
    subcategory: str | None
    amount_min: Decimal | None = None
    amount_max: Decimal | None = None
    amount_exact: Decimal | None = None
    priority: int
    is_active: bool
    hit_count: int
    last_matched_at: datetime | None
    created_at: datetime
    group_id: UUID | None = None
    position: int = 0
    label: str | None = None
    conditions: RuleConditionGroup | None = None
    actions: list[RuleAction] | None = None


class CategoryRuleCreate(BaseModel):
    pattern: str = ""
    pattern_type: str = "contains"
    merchant_clean: str | None = None
    category: str | None = None
    subcategory: str | None = None
    amount_min: Decimal | None = None
    amount_max: Decimal | None = None
    amount_exact: Decimal | None = None
    priority: int = 0
    is_active: bool = True
    label: str | None = None
    group_id: UUID | None = None
    position: int = 0
    conditions: RuleConditionGroup | None = None
    actions: list[RuleAction] | None = None

    @field_validator("pattern_type")
    @classmethod
    def validate_pattern_type(cls, v: str) -> str:
        if v not in VALID_PATTERN_TYPES:
            raise ValueError(f"pattern_type must be one of {VALID_PATTERN_TYPES}")
        return v

    @model_validator(mode="after")
    def validate_rule(self) -> "CategoryRuleCreate":
        has_legacy_target = bool(
            (self.pattern or "").strip()
            or self.amount_min is not None
            or self.amount_max is not None
            or self.amount_exact is not None
            or (self.merchant_clean or "").strip()
        )
        if self.conditions is None and not has_legacy_target:
            raise ValueError("conditions, pattern or an amount bound is required")
        if self.category is None and not self.actions:
            raise ValueError("category or an action is required")
        if self.pattern_type == "regex" and (self.pattern or "").strip():
            try:
                re.compile(self.pattern)
            except re.error as e:
                raise ValueError(f"Invalid regex pattern: {e}")
        return self


class CategoryRuleUpdate(BaseModel):
    pattern: str | None = None
    pattern_type: str | None = None
    merchant_clean: str | None = None
    category: str | None = None
    subcategory: str | None = None
    amount_min: Decimal | None = None
    amount_max: Decimal | None = None
    amount_exact: Decimal | None = None
    priority: int | None = None
    is_active: bool | None = None
    label: str | None = None
    group_id: UUID | None = None
    position: int | None = None
    conditions: RuleConditionGroup | None = None
    actions: list[RuleAction] | None = None

    @field_validator("pattern_type")
    @classmethod
    def validate_pattern_type(cls, v: str | None) -> str | None:
        if v is not None and v not in VALID_PATTERN_TYPES:
            raise ValueError(f"pattern_type must be one of {VALID_PATTERN_TYPES}")
        return v

    @model_validator(mode="after")
    def validate_regex_compiles(self) -> "CategoryRuleUpdate":
        if self.pattern_type == "regex" and self.pattern is not None:
            try:
                re.compile(self.pattern)
            except re.error as e:
                raise ValueError(f"Invalid regex pattern: {e}")
        return self


class ApplyResult(BaseModel):
    rules_applied: int
    llm_applied: int
    total_updated: int
    llm_skipped_reason: str | None = None  # set when LLM was requested but couldn't run


class RulePreviewRequest(BaseModel):
    pattern: str = ""
    pattern_type: str = "contains"
    merchant_clean: str | None = None
    category: str | None = None
    subcategory: str | None = None
    amount_min: Decimal | None = None
    amount_max: Decimal | None = None
    amount_exact: Decimal | None = None
    limit: int = 10
    # v2: preview a structured draft / existing rule
    rule_id: UUID | None = None
    conditions: RuleConditionGroup | None = None
    actions: list[RuleAction] | None = None
    priority: int = 0
    position: int = 0

    @field_validator("pattern_type")
    @classmethod
    def validate_pattern_type(cls, v: str) -> str:
        if v not in VALID_PATTERN_TYPES:
            raise ValueError(f"pattern_type must be one of {VALID_PATTERN_TYPES}")
        return v

    @model_validator(mode="after")
    def validate_regex_compiles(self) -> "RulePreviewRequest":
        if self.pattern_type == "regex" and (self.pattern or "").strip():
            try:
                re.compile(self.pattern)
            except re.error as e:
                raise ValueError(f"Invalid regex pattern: {e}")
        return self


class RulePreviewSample(BaseModel):
    id: UUID
    txn_date: str
    description_raw: str
    merchant_clean: str | None
    amount: str
    current_category: str | None
    # v2: simulated outcome of the draft rule's actions
    result_category: str | None = None
    result_merchant: str | None = None
    result_notes: str | None = None
    result_txn_type: str | None = None
    result_tags: list[str] | None = None
    winning_rule_id: UUID | None = None
    winning_rule_label: str | None = None


class RulePreviewResult(BaseModel):
    match_count: int
    samples: list[RulePreviewSample]


class RuleGroupCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    position: int = 0


class RuleGroupUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    position: int | None = None
    is_active: bool | None = None


class RuleGroupRead(BaseModel):
    model_config = {"from_attributes": True}
    id: UUID
    name: str
    position: int
    is_active: bool
    created_at: datetime


class RuleReorderItem(BaseModel):
    id: UUID
    group_id: UUID | None = None
    position: int | None = None


class RuleReorderRequest(BaseModel):
    items: list[RuleReorderItem]


class RuleRunRead(BaseModel):
    model_config = {"from_attributes": True}
    id: UUID
    person_id: UUID
    rule_id: UUID | None
    trigger: str
    scanned: int
    matched: int
    changed: int
    error: str | None
    started_at: datetime
    finished_at: datetime | None
    duration_ms: int | None


class RuleHealthItem(BaseModel):
    id: UUID
    label: str | None
    category: str
    source: str
    is_active: bool
    hit_count: int
    last_matched_at: datetime | None
    reason: str  # never_matched | stale | recent_error | similar:<id>


class RuleHealthResponse(BaseModel):
    never_matched: list[RuleHealthItem] = Field(default_factory=list)
    recent_errors: list[RuleHealthItem] = Field(default_factory=list)
    similar: list[RuleHealthItem] = Field(default_factory=list)


class RuleImportRequest(BaseModel):
    rules: list[CategoryRuleCreate]
    dry_run: bool = False


class RuleImportResult(BaseModel):
    dry_run: bool
    would_create: int
    created: int
    skipped_duplicates: int


class CustomCategoryCreate(BaseModel):
    name: str


class CustomCategoryUpdate(BaseModel):
    name: str


class CustomCategoryRead(BaseModel):
    model_config = {"from_attributes": True}
    id: UUID
    name: str
    created_at: datetime
