from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, model_validator


class AttributionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    utm_source: str | None = Field(default=None, max_length=40)
    utm_medium: str | None = Field(default=None, max_length=40)
    utm_campaign: str | None = Field(default=None, max_length=120)
    utm_content: str | None = Field(default=None, max_length=80)


class ConsentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    accepted: StrictBool
    version: str = Field(min_length=1, max_length=80)
    purposes: list[str] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def unique_purposes(self) -> "ConsentIn":
        if len(set(self.purposes)) != len(self.purposes):
            raise ValueError("Finalidades de consentimento repetidas.")
        return self


class CaptureIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    landing_page_slug: str = Field(min_length=1, max_length=80)
    visit_id: UUID
    occurred_at: AwareDatetime
    nome: str = Field(min_length=1, max_length=120)
    contato: str | None = Field(default=None, max_length=254)
    email: str | None = Field(default=None, max_length=254)
    telefone: str | None = Field(default=None, max_length=40)
    empresa: str | None = Field(default=None, max_length=120)
    segmento: str = Field(min_length=1, max_length=40)
    service_type_slug: str = Field(min_length=1, max_length=80)
    porte_equipe: int = Field(ge=1, le=100000)
    consent: ConsentIn
    attribution: AttributionIn = Field(default_factory=AttributionIn)


class EventIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tipo: Literal["landing_view", "form_start"]
    occurred_at: AwareDatetime
    visit_id: UUID
    landing_page_slug: str = Field(min_length=1, max_length=80)
    attribution: AttributionIn = Field(default_factory=AttributionIn)


class InstagramMetricIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    post_shortcode: str = Field(min_length=1, max_length=120)
    origem: Literal["insights", "manual"]
    coletado_em: AwareDatetime
    alcance: int = Field(ge=0)
    impressoes: int = Field(ge=0)
    cliques_link: int = Field(ge=0)
    notas: str | None = Field(default=None, max_length=500)


class DashboardEventIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tipo: Literal[
        "lead_qualified", "demo_booked", "proposal_sent", "deal_won", "deal_lost",
        "maintenance_rule_created", "reminder_scheduled", "reminder_sent",
        "maintenance_confirmed", "maintenance_rescheduled",
    ]
    occurred_at: AwareDatetime
    lead_id: UUID | None = None
    visit_id: UUID | None = None
    campaign_slug: str | None = Field(default=None, max_length=80)
    post_shortcode: str | None = Field(default=None, max_length=120)
    landing_page_slug: str | None = Field(default=None, max_length=80)
    utm_content: str | None = Field(default=None, max_length=80)
    segmento: str | None = Field(default=None, max_length=40)
    service_type_slug: str | None = Field(default=None, max_length=80)
    propriedades: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def requires_entity(self) -> "DashboardEventIn":
        if self.tipo.startswith("maintenance_") or self.tipo.startswith("reminder_"):
            if self.lead_id is None:
                raise ValueError("Eventos de produto exigem lead_id.")
        elif self.lead_id is None and self.visit_id is None:
            raise ValueError("Informe lead_id ou visit_id.")
        return self


class PrivacyRequestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lead_id: UUID
    tipo: Literal["acesso", "correcao", "eliminacao", "portabilidade", "revogacao"]


class PrivacyRevocationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    finalidades: list[Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{1,39}$")]] = Field(
        min_length=1, max_length=10
    )

    @model_validator(mode="after")
    def unique_purposes(self) -> "PrivacyRevocationIn":
        if len(set(self.finalidades)) != len(self.finalidades):
            raise ValueError("Finalidades repetidas.")
        return self


class PrivacyCorrectionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nome: str | None = Field(default=None, min_length=1, max_length=120)
    email: str | None = Field(default=None, max_length=254)
    telefone: str | None = Field(default=None, max_length=40)
    empresa: str | None = Field(default=None, max_length=120)

    @model_validator(mode="after")
    def has_field(self) -> "PrivacyCorrectionIn":
        if not any((self.nome, self.email, self.telefone, self.empresa)):
            raise ValueError("Informe ao menos um campo para correção.")
        return self


class PrivacyEliminationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    motivo: Literal["TITULAR_SOLICITOU", "RETENCAO_EXPIRADA", "ERRO_DE_COLETA"] = (
        "TITULAR_SOLICITOU"
    )
