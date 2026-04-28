from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PersonageTextImportSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(description="Character name or short label")
    role: str = Field(description="Character role in the story")
    appearance: str = Field(description="Appearance and recognizable features")
    clothing: str = Field(description="Clothing and visual styling")
    age_marker: Literal["Adult 18-25", "Adult 26-40", "Adult 40+"] = Field(description="Adult age bracket only")
    personality: str = Field(description="Personality and behavior")
    voice_style: str = Field(description="Voice, language, delivery")
    backstory: str = Field(description="Short backstory")
    motivation: str = Field(description="Motivation or goal")
    habits: str = Field(description="Habits and recurring behaviors")
    signature_gestures: str = Field(description="Signature gestures or body language")
    props: str = Field(description="Props or associated objects")
    relationships: str = Field(description="Relationships with other characters")
    boundaries: str = Field(description="Non-negotiables, restrictions, taboos")
