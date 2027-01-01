import re
from datetime import datetime
from decimal import Decimal
from uuid import UUID
from pydantic import BaseModel, field_validator, model_validator


VALID_PATTERN_TYPES = {"contains", "exact", "regex"}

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


class CategoryRuleCreate(BaseModel):
    pattern: str = ""
    pattern_type: str = "contains"
    merchant_clean: str | None = None
    category: str
    subcategory: str | None = None
    amount_min: Decimal | None = None
    amount_max: Decimal | None = None
    amount_exact: Decimal | None = None
    priority: int = 0
    is_active: bool = True

    @field_validator("pattern_type")
    @classmethod
    def validate_pattern_type(cls, v: str) -> str:
        if v not in VALID_PATTERN_TYPES:
            raise ValueError(f"pattern_type must be one of {VALID_PATTERN_TYPES}")
        return v

    @model_validator(mode="after")
    def validate_regex_compiles(self) -> "CategoryRuleCreate":
        if not (self.pattern or "").strip() and self.amount_min is None and self.amount_max is None and self.amount_exact is None:
            raise ValueError("pattern or an amount bound is required")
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
    amount_min: Decimal | None = None
    amount_max: Decimal | None = None
    amount_exact: Decimal | None = None
    limit: int = 10

    @field_validator("pattern_type")
    @classmethod
    def validate_pattern_type(cls, v: str) -> str:
        if v not in VALID_PATTERN_TYPES:
            raise ValueError(f"pattern_type must be one of {VALID_PATTERN_TYPES}")
        return v

    @model_validator(mode="after")
    def validate_regex_compiles(self) -> "RulePreviewRequest":
        if self.pattern_type == "regex":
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


class RulePreviewResult(BaseModel):
    match_count: int
    samples: list[RulePreviewSample]


class CustomCategoryCreate(BaseModel):
    name: str


class CustomCategoryUpdate(BaseModel):
    name: str


class CustomCategoryRead(BaseModel):
    model_config = {"from_attributes": True}
    id: UUID
    name: str
    created_at: datetime
