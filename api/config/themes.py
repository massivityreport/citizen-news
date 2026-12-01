"""Typed, validated loader for config/themes.yaml (the fixed list of topic themes, in display order)."""

from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

DEFAULT_PATH = Path(__file__).with_name("themes.yaml")


class Theme(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,29}$")  # fits topics.theme (String(30))
    label: str = Field(min_length=1, max_length=40)
    hint: str = Field(min_length=1)


class ThemeList(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    themes: tuple[Theme, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_keys(self):
        keys = [t.key for t in self.themes]
        if len(set(keys)) != len(keys):
            raise ValueError("clés de thème en double")
        return self

    @property
    def keys(self) -> tuple[str, ...]:
        return tuple(t.key for t in self.themes)

    def label(self, key: str) -> str:
        return next(t.label for t in self.themes if t.key == key)


def load_themes(path: Path | str = DEFAULT_PATH) -> ThemeList:
    """Load and validate the themes; raises pydantic.ValidationError on a malformed file."""
    return ThemeList.model_validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {})


@lru_cache
def get_themes() -> ThemeList:
    return load_themes()
