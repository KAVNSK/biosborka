
from dataclasses import dataclass, asdict, field
from typing import Optional
from uuid import uuid4


@dataclass
class ExtractedRecord:

    source_file: str

    source_format: str

    content_type: str

    source_location: str

    record_id: str = field(
        default_factory=lambda: uuid4().hex
    )

    content: Optional[str] = None

    image_path: Optional[str] = None

    original_compound_id: Optional[str] = None

    metadata: dict = field(default_factory=dict)

    def to_dict(self):

        return asdict(self)
