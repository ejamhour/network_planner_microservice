"""Declarative, simultaneous outages for a single simulation."""
from pydantic import BaseModel, ConfigDict, Field, model_validator
import tomlkit


class FailureScenario(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    name: str = Field(min_length=1)
    description: str = ''
    weight: float = Field(default=1.0, ge=0, allow_inf_nan=False, strict=True)
    links: list[tuple[str, str]] = Field(default_factory=list)
    interfaces: list[str] = Field(default_factory=list)
    devices: list[str] = Field(default_factory=list)

    @model_validator(mode='after')
    def check_resources(self):
        if not (self.links or self.interfaces or self.devices):
            raise ValueError('Specify at least one link, interface or device')
        return self


def read_failures(path):
    try:
        data = tomlkit.parse(path.read_text(encoding='utf-8-sig')).unwrap()
    except (OSError, ValueError, tomlkit.exceptions.TOMLKitError) as exc:
        raise ValueError(f'Cannot read {path.name}: {exc}') from exc
    if set(data) != {'scenarios'} or not isinstance(data['scenarios'], list) or not data['scenarios']:
        raise ValueError('Expected one or more [[scenarios]] tables')
    rows = [FailureScenario.model_validate(row).model_dump() for row in data['scenarios']]
    if len({r['name'] for r in rows}) != len(rows):
        raise ValueError('Scenario names must be unique')
    if not any(row['weight'] for row in rows):
        raise ValueError('At least one scenario weight must be positive')
    return rows
