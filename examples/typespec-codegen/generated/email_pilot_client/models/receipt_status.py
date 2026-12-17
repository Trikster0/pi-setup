from enum import StrEnum


class ReceiptStatus(StrEnum):
    PENDING = "pending"
    PROCESSED = "processed"

    def __str__(self) -> str:
        return str(self.value)
