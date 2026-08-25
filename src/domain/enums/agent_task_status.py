from enum import StrEnum


class AgentTaskStatus(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    RETRY = "RETRY"
    BLOCKED = "BLOCKED"

