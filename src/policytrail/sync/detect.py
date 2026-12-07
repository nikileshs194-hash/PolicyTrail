"""Change detection: cheap HEAD comparison first, SHA-256 after download.

Dates alone are not trusted: the server's Last-Modified changes when a file is re-uploaded
unchanged (Budget 2025-26: presented 1 Feb 2025, archive copy dated 24 Nov 2025), and the same
speech can live at two URLs. So the verdict on *content* always comes from the hash.
"""

from __future__ import annotations

from dataclasses import dataclass

from .http import HeadInfo
from .manifest import FileRec


@dataclass
class HeadVerdict:
    unchanged: bool
    learn_metadata: bool  # file record has no ETag/Last-Modified yet; store what the server says


def head_vs_file(head: HeadInfo, rec: FileRec) -> HeadVerdict:
    """Compare a HEAD response with the stored file record.

    Preference order: ETag, then Last-Modified (+ size), then size alone. Size alone is used
    only when we have never recorded server metadata (e.g. files imported from disk); in that
    case the first match also teaches the record the server's ETag / Last-Modified.
    """
    size_ok = head.content_length is None or head.content_length == rec.bytes
    if head.etag and rec.http_etag:
        return HeadVerdict(head.etag == rec.http_etag and size_ok, False)
    if head.last_modified and rec.http_last_modified:
        return HeadVerdict(head.last_modified == rec.http_last_modified and size_ok, False)
    if head.content_length is not None:
        same = head.content_length == rec.bytes
        return HeadVerdict(same, same and bool(head.etag or head.last_modified))
    return HeadVerdict(False, False)  # nothing to compare: fall back to downloading
