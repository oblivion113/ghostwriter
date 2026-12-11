from __future__ import annotations

import re
import secrets
from collections import Counter
from dataclasses import dataclass

from ghostwriter.model import Attachment


class PlaceholderIntegrityError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class PlaceholderBinding:
    placeholder: str
    editor_token: str


class AttachmentProtector:
    def __init__(
        self,
        text: str,
        attachments: list[Attachment],
        *,
        nonce: str | None = None,
    ) -> None:
        self.nonce = nonce or secrets.token_hex(8).upper()
        # Match longer tokens before shorter prefixes (e.g. @src/app.py before @src/).
        ordered_tokens = sorted(
            dict.fromkeys(attachment.editor_token for attachment in attachments if attachment.editor_token),
            key=len,
            reverse=True,
        )
        self._token_pattern = (
            re.compile("|".join(re.escape(token) for token in ordered_tokens))
            if ordered_tokens
            else None
        )
        bindings: list[PlaceholderBinding] = []
        if self._token_pattern is not None:
            for index, match in enumerate(self._token_pattern.finditer(text)):
                placeholder = f"__GW_{self.nonce}_ATTACHMENT_{index:04d}__"
                bindings.append(PlaceholderBinding(placeholder, match.group(0)))
        self.bindings = bindings
        self._expected_counts = Counter(binding.editor_token for binding in bindings)
        self._placeholder_pattern = re.compile(
            rf"__GW_{re.escape(self.nonce)}_ATTACHMENT_\d{{4}}__"
        )

    def protect(self, text: str) -> str:
        if self._token_pattern is None or not self.bindings:
            return text
        found = Counter(match.group(0) for match in self._token_pattern.finditer(text))
        for editor_token, expected_count in self._expected_counts.items():
            if found.get(editor_token, 0) != expected_count:
                raise PlaceholderIntegrityError(
                    f"Attachment marker count changed for {editor_token}. "
                    "Restore the missing marker or remove the attachment."
                )

        grouped: dict[str, list[str]] = {}
        for binding in self.bindings:
            grouped.setdefault(binding.editor_token, []).append(binding.placeholder)
        cursors = {token: iter(placeholders) for token, placeholders in grouped.items()}
        return self._token_pattern.sub(lambda match: next(cursors[match.group(0)]), text)

    def restore(self, protected: str) -> str:
        expected = {binding.placeholder for binding in self.bindings}
        found = self._placeholder_pattern.findall(protected)
        counts = Counter(found)
        if len(found) != len(expected) or set(found) != expected:
            missing = sorted(expected - counts.keys())
            duplicated = sorted(item for item, count in counts.items() if count > 1)
            details: list[str] = []
            if missing:
                details.append(f"missing {', '.join(missing)}")
            if duplicated:
                details.append(f"duplicated {', '.join(duplicated)}")
            if not details:
                details.append("unexpected placeholder token")
            raise PlaceholderIntegrityError(
                "The model changed protected attachment placeholders: " + "; ".join(details)
            )

        if not self.bindings:
            return protected
        lookup = {binding.placeholder: binding.editor_token for binding in self.bindings}
        return self._placeholder_pattern.sub(lambda match: lookup[match.group(0)], protected)
