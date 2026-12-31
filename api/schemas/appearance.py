from pydantic import BaseModel


class AppearanceSettingsRead(BaseModel):
    theme_switching_enabled: bool


class AppearanceSettingsUpdate(BaseModel):
    theme_switching_enabled: bool
