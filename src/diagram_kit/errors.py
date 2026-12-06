"""diagram_kit 的错误类型：错误码/消息/下一步，由插件映射成 C4 信封。"""
from __future__ import annotations


class KitError(Exception):
    def __init__(self, code: str, message: str, next_action: str = ""):
        super().__init__(message)
        self.code = code
        self.message = message
        self.next_action = next_action
