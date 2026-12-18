from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class WeatherSnapshot:
    region: str
    date: str
    summary: str
    source: str


class BaseWeatherProvider(ABC):
    @abstractmethod
    def current(self, region: str) -> WeatherSnapshot | None:
        raise NotImplementedError


class ManualWeatherProvider(BaseWeatherProvider):
    def __init__(self, snapshots: dict[str, WeatherSnapshot] | None = None):
        self.snapshots = snapshots or {}

    def current(self, region: str) -> WeatherSnapshot | None:
        return self.snapshots.get(region)