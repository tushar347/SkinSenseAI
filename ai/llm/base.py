from abc import ABC, abstractmethod
from typing import Any


class BaseExplanationProvider(ABC):
    @abstractmethod
    def explain(self, structured_result: dict[str, Any]) -> str:
        raise NotImplementedError